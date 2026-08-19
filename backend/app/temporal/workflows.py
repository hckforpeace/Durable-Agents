from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

# Temporal re-imports and instruments every module a workflow touches, so accidental use of the
# clock, randomness or I/O fails loudly during replay. This block opts these imports out of that:
# they are pure data types, pure functions and activity stubs, so they are safe to import once
# normally. Anything non-deterministic must be imported inside an activity instead.
with workflow.unsafe.imports_passed_through():
    from app.domain.tools import select_tools
    from app.domain.transcript import Transcript
    from app.domain.truncation import carry_over_for_next_step, truncate_transcript
    from app.domain.types import StepOutcome
    from app.temporal.activities import Activities
    from app.temporal.io import (
        CallModelInput,
        CallToolInput,
        ListToolsInput,
        RecordEventInput,
        RunInput,
        RunOutcome,
    )

MODEL_TIMEOUT = timedelta(minutes=5)
TOOL_TIMEOUT = timedelta(minutes=10)
LIST_TOOLS_TIMEOUT = timedelta(seconds=30)
EVENT_TIMEOUT = timedelta(seconds=30)

RETRY = RetryPolicy(maximum_attempts=3, initial_interval=timedelta(seconds=1))


@workflow.defn
class HarnessWorkflow:
    def __init__(self) -> None:
        # seq is assigned here rather than by the database because workflow state is re-derived
        # identically on every replay. A retried write therefore carries the number it carried the
        # first time, and the projection's unique constraint turns it into a no-op. Reading the
        # next number from Postgres instead would be non-deterministic and would corrupt replay.
        # It is seeded from the run input rather than zero so that it keeps counting across a
        # continue-as-new, where the timeline is one run but the history is several.
        self._seq = 0
        self._paused = False

    # Pause state lives here rather than in a database column the workflow reads. Signals are
    # recorded in the event history, so a pause survives a worker crash and replays identically;
    # a query against Postgres would be non-deterministic and would corrupt replay. The runs table
    # mirrors this for the UI, but execution follows the signal.
    @workflow.signal
    def pause(self) -> None:
        self._paused = True

    @workflow.signal
    def resume(self) -> None:
        self._paused = False

    @workflow.query
    def is_paused(self) -> bool:
        return self._paused

    @workflow.run
    async def run(self, params: RunInput) -> RunOutcome:
        spec = params.spec
        self._seq = params.seq
        self._paused = params.paused

        async def emit(kind: str, step_position: int | None = None, **payload: object) -> None:
            self._seq += 1
            await workflow.execute_activity_method(
                Activities.record_event,
                RecordEventInput(
                    run_id=params.run_id,
                    seq=self._seq,
                    kind=kind,
                    step_position=step_position,
                    payload=dict(payload),
                ),
                start_to_close_timeout=EVENT_TIMEOUT,
                retry_policy=RETRY,
            )

        if params.start_at == 0:
            await emit("run.started", steps=len(spec.steps))

        # Fetching the tool schemas once, through an activity, is what freezes them for the life
        # of the run: on replay Temporal returns the recorded result instead of re-asking the MCP
        # servers. A run resumed next week therefore sees the schemas it started with, even if a
        # server has been upgraded since. Workflow versioning, for free. The same reasoning is why
        # they are handed to the next execution across a continue-as-new rather than re-fetched.
        available = params.tool_schemas
        if available is None:
            servers = sorted({s for step in spec.steps for s in step.tool_servers})
            available = await workflow.execute_activity_method(
                Activities.list_tools,
                ListToolsInput(servers=servers, run_id=params.run_id, owner_id=params.owner_id),
                start_to_close_timeout=LIST_TOOLS_TIMEOUT,
                retry_policy=RETRY,
            )

        outcomes: list[StepOutcome] = list(params.completed)
        carry_over = params.carry_over

        for index, step in enumerate(spec.steps[params.start_at :], start=params.start_at):
            tools = select_tools(available, step.tool_servers)
            transcript = Transcript.for_step(step.instructions, carry_over)
            turns = 0
            hit_limit = True
            await emit("step.started", step.position, instructions=step.instructions)

            while turns < step.max_turns:
                # A pause takes effect between turns. An activity already in flight is allowed to
                # finish: an HTTP request to the model cannot be un-sent, and abandoning it would
                # leave the transcript describing a turn that never completed.
                if self._paused:
                    await emit("run.paused", step.position, turn=turns)
                    await workflow.wait_condition(lambda: not self._paused)
                    await emit("run.resumed", step.position, turn=turns)

                turns += 1
                response = await workflow.execute_activity_method(
                    Activities.call_model,
                    CallModelInput(messages=transcript.messages, tools=tools, model=spec.model),
                    start_to_close_timeout=MODEL_TIMEOUT,
                    retry_policy=RETRY,
                )
                transcript.add_response(response)
                await emit(
                    "model.responded",
                    step.position,
                    turn=turns,
                    content=response.content,
                    tool_calls=[c.name for c in response.tool_calls],
                )

                if response.is_final:
                    hit_limit = False
                    break

                # Sequential, not concurrent. Tool calls in one turn can depend on each other
                # (write then read), and a deterministic order keeps the replayed history stable.
                for call in response.tool_calls:
                    result = await workflow.execute_activity_method(
                        Activities.call_tool,
                        CallToolInput(
                            call=call,
                            run_id=params.run_id,
                            owner_id=params.owner_id,
                            # Derived from the run, step, turn and the model's own call id, so the
                            # same logical call computes the same key on every replay and retry.
                            idempotency_key=f"{params.run_id}:{step.position}:{turns}:{call.id}",
                        ),
                        start_to_close_timeout=TOOL_TIMEOUT,
                        retry_policy=RETRY,
                    )
                    transcript.add_tool_result(result)
                    await emit(
                        "tool.called",
                        step.position,
                        turn=turns,
                        name=call.name,
                        arguments=call.arguments,
                        is_error=result.is_error,
                    )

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
            await emit(
                "step.finished",
                step.position,
                turns_used=turns,
                hit_turn_limit=hit_limit,
                summary=carry_over,
            )

            # An agent run has no natural bound on its history: every model call, tool call and
            # timeline event costs Temporal history events, and a history that grows without limit
            # eventually hits the server's hard cap and the run dies. continue-as-new is the answer
            # — finish this execution, start a fresh one with an empty history, same workflow id.
            #
            # The boundary is deliberately between steps. Everything needed to carry on is bounded
            # here: the carry-over summary, the finished outcomes, the frozen schemas. Mid-step the
            # hand-over would be the full transcript, which is exactly the unbounded thing being
            # escaped from.
            history = workflow.info().get_current_history_length()
            over_budget = (
                history >= params.max_history_events
                if params.max_history_events is not None
                else workflow.info().is_continue_as_new_suggested()
            )
            if over_budget and index + 1 < len(spec.steps):
                await emit("run.continued", step.position, history_length=history)
                workflow.continue_as_new(
                    RunInput(
                        run_id=params.run_id,
                        spec=spec,
                        params=params.params,
                        # Rebuilt field by field, so anything added to RunInput and forgotten here
                        # silently becomes its default halfway through a long run. owner_id
                        # defaulting to "" would strand every later tool call with no credentials.
                        owner_id=params.owner_id,
                        start_at=index + 1,
                        seq=self._seq,
                        # Carried, not dropped: a run paused at a step boundary must still be
                        # paused after the hand-over.
                        paused=self._paused,
                        carry_over=carry_over,
                        completed=outcomes,
                        tool_schemas=available,
                        max_history_events=params.max_history_events,
                    )
                )

        await emit("run.finished", final_summary=carry_over)
        return RunOutcome(steps=outcomes, final_summary=carry_over)
