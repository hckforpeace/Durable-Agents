import uuid

import pytest
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from app.db.fake import FakeEventSink, FakeInvocationStore
from app.domain.types import HarnessSpec, ModelResponse, StepSpec, ToolCall, ToolSchema
from app.llm.scripted import ScriptedModel
from app.mcp.fake import FakeToolRegistry
from app.temporal.activities import Activities
from app.temporal.io import RunInput
from app.temporal.workflows import HarnessWorkflow

pytestmark = pytest.mark.integration

WRITE_FILE = ToolSchema(
    name="write_file",
    description="Write content to a file",
    input_schema={"type": "object", "properties": {"path": {"type": "string"}}},
)


def one_step(instructions: str = "Do the thing.", servers: list[str] | None = None) -> HarnessSpec:
    return HarnessSpec(
        name="test",
        steps=[StepSpec(position=0, instructions=instructions, tool_servers=servers or [])],
    )


async def run_workflow(
    env: WorkflowEnvironment,
    spec: HarnessSpec,
    model: ScriptedModel,
    tools: FakeToolRegistry,
    events: FakeEventSink | None = None,
):
    activities = Activities(
        model=model,
        tools=tools,
        events=events or FakeEventSink(),
        invocations=FakeInvocationStore(),
    )
    queue = f"test-{uuid.uuid4()}"
    async with Worker(
        env.client,
        task_queue=queue,
        workflows=[HarnessWorkflow],
        activities=[
            activities.list_tools,
            activities.call_model,
            activities.call_tool,
            activities.record_event,
        ],
    ):
        return await env.client.execute_workflow(
            HarnessWorkflow.run,
            RunInput(run_id=str(uuid.uuid4()), spec=spec),
            id=f"run-{uuid.uuid4()}",
            task_queue=queue,
        )


async def test_a_step_that_needs_no_tools_finishes_in_one_turn():
    async with await WorkflowEnvironment.start_time_skipping() as env:
        model = ScriptedModel(script=[ModelResponse(content="all done")])
        result = await run_workflow(env, one_step(), model, FakeToolRegistry())

    assert result.final_summary == "all done"
    assert result.steps[0].turns_used == 1
    assert not result.steps[0].hit_turn_limit
    assert model.call_count == 1


async def test_tool_call_then_final_answer():
    async with await WorkflowEnvironment.start_time_skipping() as env:
        model = ScriptedModel(
            script=[
                ModelResponse(
                    tool_calls=[
                        ToolCall(id="c1", name="filesystem__write_file", arguments={"path": "a.md"})
                    ]
                ),
                ModelResponse(content="wrote the file"),
            ]
        )
        tools = FakeToolRegistry(schemas={"filesystem": [WRITE_FILE]})
        result = await run_workflow(env, one_step(servers=["filesystem"]), model, tools)

    assert result.final_summary == "wrote the file"
    assert result.steps[0].turns_used == 2
    assert tools.count("write_file") == 1
    # The tool result must reach the model, otherwise the second turn is answering blind.
    assert any(m.content == "ok: write_file" for m in model.calls[1].messages)


async def test_only_the_steps_allowed_tools_are_offered():
    async with await WorkflowEnvironment.start_time_skipping() as env:
        model = ScriptedModel(script=[ModelResponse(content="done")])
        tools = FakeToolRegistry(
            schemas={
                "filesystem": [WRITE_FILE],
                "fetch": [ToolSchema(name="fetch", description="", input_schema={})],
            }
        )
        await run_workflow(env, one_step(servers=["fetch"]), model, tools)

    offered = [t["function"]["name"] for t in model.calls[0].tools]
    assert offered == ["fetch__fetch"]


async def test_each_step_starts_a_fresh_transcript_carrying_only_a_summary():
    spec = HarnessSpec(
        name="two-step",
        steps=[
            StepSpec(position=0, instructions="Research."),
            StepSpec(position=1, instructions="Report."),
        ],
    )
    async with await WorkflowEnvironment.start_time_skipping() as env:
        model = ScriptedModel(
            script=[ModelResponse(content="found three sources"), ModelResponse(content="report")]
        )
        await run_workflow(env, spec, model, FakeToolRegistry())

    second = model.calls[1].messages
    assert second[0].content == "Report."
    assert "found three sources" in second[1].content
    # The first step's own system prompt must not leak into the second step.
    assert not any("Research." in m.content for m in second)


async def test_a_step_that_never_stops_hits_its_turn_limit():
    call = ToolCall(id="c1", name="filesystem__write_file", arguments={})
    async with await WorkflowEnvironment.start_time_skipping() as env:
        model = ScriptedModel(script=[ModelResponse(tool_calls=[call]) for _ in range(3)])
        tools = FakeToolRegistry(schemas={"filesystem": [WRITE_FILE]})
        spec = HarnessSpec(
            name="looper",
            steps=[
                StepSpec(position=0, instructions="Loop.", tool_servers=["filesystem"], max_turns=3)
            ],
        )
        result = await run_workflow(env, spec, model, tools)

    assert result.steps[0].hit_turn_limit
    assert result.steps[0].turns_used == 3
    assert model.call_count == 3


async def test_a_failing_tool_is_reported_to_the_model_not_raised():
    def boom(_: dict) -> str:
        raise RuntimeError("disk full")

    async with await WorkflowEnvironment.start_time_skipping() as env:
        model = ScriptedModel(
            script=[
                ModelResponse(
                    tool_calls=[ToolCall(id="c1", name="filesystem__write_file", arguments={})]
                ),
                ModelResponse(content="recovered"),
            ]
        )
        tools = FakeToolRegistry(
            schemas={"filesystem": [WRITE_FILE]}, handlers={"filesystem__write_file": boom}
        )
        result = await run_workflow(env, one_step(servers=["filesystem"]), model, tools)

    assert result.final_summary == "recovered"
    assert any("ERROR: disk full" in m.content for m in model.calls[1].messages)


async def test_the_timeline_records_every_turn_in_order():
    async with await WorkflowEnvironment.start_time_skipping() as env:
        model = ScriptedModel(
            script=[
                ModelResponse(
                    tool_calls=[
                        ToolCall(id="c1", name="filesystem__write_file", arguments={"path": "a.md"})
                    ]
                ),
                ModelResponse(content="wrote the file"),
            ]
        )
        events = FakeEventSink()
        tools = FakeToolRegistry(schemas={"filesystem": [WRITE_FILE]})
        await run_workflow(env, one_step(servers=["filesystem"]), model, tools, events)

    assert events.kinds() == [
        "run.started",
        "step.started",
        "model.responded",
        "tool.called",
        "model.responded",
        "step.finished",
        "run.finished",
    ]
    # Gapless and ascending: the UI's `seq > cursor` polling depends on it, and a hole would mean
    # an event was assigned a number and never written.
    assert events.seqs() == [1, 2, 3, 4, 5, 6, 7]

    tool_event = events.records[3]
    assert tool_event.step_position == 0
    assert tool_event.payload == {
        "turn": 1,
        "name": "filesystem__write_file",
        "arguments": {"path": "a.md"},
        "is_error": False,
    }
