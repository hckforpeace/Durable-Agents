from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from app.domain.tools import select_tools
    from app.domain.transcript import Transcript
    from app.domain.truncation import carry_over_for_next_step, truncate_transcript
    from app.domain.types import StepOutcome
    from app.temporal.activities import Activities
    from app.temporal.io import CallModelInput, CallToolInput, RunInput, RunOutcome

MODEL_TIMEOUT = timedelta(minutes=5)
TOOL_TIMEOUT = timedelta(minutes=10)
LIST_TOOLS_TIMEOUT = timedelta(seconds=30)

RETRY = RetryPolicy(maximum_attempts=3, initial_interval=timedelta(seconds=1))


@workflow.defn
class HarnessWorkflow:
    @workflow.run
    async def run(self, params: RunInput) -> RunOutcome:
        spec = params.spec

        # Fetching the tool schemas once, through an activity, is what freezes them for the life
        # of the run: on replay Temporal returns the recorded result instead of re-asking the MCP
        # servers. A run resumed next week therefore sees the schemas it started with, even if a
        # server has been upgraded since. Workflow versioning, for free.
        servers = sorted({s for step in spec.steps for s in step.tool_servers})
        available = await workflow.execute_activity_method(
            Activities.list_tools,
            servers,
            start_to_close_timeout=LIST_TOOLS_TIMEOUT,
            retry_policy=RETRY,
        )

        outcomes: list[StepOutcome] = []
        carry_over = ""

        for step in spec.steps:
            tools = select_tools(available, step.tool_servers)
            transcript = Transcript.for_step(step.instructions, carry_over)
            turns = 0
            hit_limit = True

            while turns < step.max_turns:
                turns += 1
                response = await workflow.execute_activity_method(
                    Activities.call_model,
                    CallModelInput(messages=transcript.messages, tools=tools, model=spec.model),
                    start_to_close_timeout=MODEL_TIMEOUT,
                    retry_policy=RETRY,
                )
                transcript.add_response(response)

                if response.is_final:
                    hit_limit = False
                    break

                # Sequential, not concurrent. Tool calls in one turn can depend on each other
                # (write then read), and a deterministic order keeps the replayed history stable.
                for call in response.tool_calls:
                    result = await workflow.execute_activity_method(
                        Activities.call_tool,
                        CallToolInput(call=call),
                        start_to_close_timeout=TOOL_TIMEOUT,
                        retry_policy=RETRY,
                    )
                    transcript.add_tool_result(result)

                transcript, _ = truncate_transcript(transcript)

            carry_over = carry_over_for_next_step(transcript)
            outcomes.append(
                StepOutcome(
                    position=step.position,
                    summary=carry_over,
                    turns_used=turns,
                    hit_turn_limit=hit_limit,
                )
            )

        return RunOutcome(steps=outcomes, final_summary=carry_over)
