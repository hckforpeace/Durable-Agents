import asyncio
import contextlib
import uuid
from dataclasses import dataclass, field
from typing import Any

import pytest
from sqlalchemy import select
from temporalio.client import Client, WorkflowHandle
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from app.db.fake import FakeEventSink, FakeInvocationStore
from app.db.invocations import ToolInvocationStore
from app.db.models import RunEvent
from app.db.projection import RunProjection
from app.domain.types import (
    HarnessSpec,
    Message,
    ModelResponse,
    StepSpec,
    ToolCall,
    ToolResult,
    ToolSchema,
)
from app.llm.scripted import ScriptedModel
from app.mcp.fake import FakeToolRegistry
from app.temporal.activities import Activities
from app.temporal.io import RunInput
from app.temporal.workflows import HarnessWorkflow

pytestmark = pytest.mark.integration

# These tests kill a worker mid-run and start another, then assert what did and did not run a
# second time. Real time, not the time-skipping environment: with no worker polling, a skipped
# clock would race past the activities' start_to_close timeouts and fail them spuriously.
#
# Both the model and the tool registry are gated, so the test can stop a worker at an exact point
# instead of racing a poll loop. Their call logs live on the instance and are handed to both
# workers, which is what makes "was this re-executed?" answerable at all.

WRITE_FILE = ToolSchema(
    name="write_file",
    description="Write content to a file",
    input_schema={"type": "object", "properties": {"path": {"type": "string"}}},
)


@dataclass
class GatedModel:
    inner: ScriptedModel
    block_at_call: int = 0  # 1-based; 0 disables the gate
    reached: asyncio.Event = field(default_factory=asyncio.Event)
    release: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def call_count(self) -> int:
        return self.inner.call_count

    async def complete(
        self, messages: list[Message], tools: list[dict[str, Any]], model: str | None = None
    ) -> ModelResponse:
        if self.inner.call_count + 1 == self.block_at_call:
            self.reached.set()
            await self.release.wait()
        return await self.inner.complete(messages, tools, model)


@dataclass
class GatedTools:
    inner: FakeToolRegistry
    block_at_call: int = 0
    reached: asyncio.Event = field(default_factory=asyncio.Event)
    release: asyncio.Event = field(default_factory=asyncio.Event)

    def count(self, tool: str) -> int:
        return self.inner.count(tool)

    async def list_tools(
        self, servers: list[str], run_id: str = "", owner_id: str = ""
    ) -> dict[str, list[ToolSchema]]:
        return await self.inner.list_tools(servers, run_id, owner_id)

    async def call(
        self,
        server: str,
        tool: str,
        arguments: dict[str, Any],
        call_id: str,
        run_id: str = "",
        owner_id: str = "",
    ) -> ToolResult:
        # Records the invocation first, then blocks. That ordering is the point: the side effect
        # has happened when the worker dies, but Temporal never learns the result.
        result = await self.inner.call(server, tool, arguments, call_id, run_id, owner_id)
        if len(self.inner.invocations) == self.block_at_call:
            self.reached.set()
            await self.release.wait()
        return result


def make_worker(
    client: Client,
    queue: str,
    model: Any,
    tools: Any,
    events: FakeEventSink | None = None,
    invocations: Any = None,
) -> Worker:
    activities = Activities(
        model=model,
        tools=tools,
        events=events or FakeEventSink(),
        invocations=invocations or FakeInvocationStore(),
    )
    return Worker(
        client,
        task_queue=queue,
        workflows=[HarnessWorkflow],
        activities=[
            activities.list_tools,
            activities.call_model,
            activities.call_tool,
            activities.record_event,
        ],
    )


async def crash(worker_task: asyncio.Task) -> None:
    # Cancelling the run task rather than calling shutdown(): a graceful shutdown waits for
    # in-flight activities to finish, which is not a crash.
    worker_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await worker_task


async def wait_for(event: asyncio.Event, what: str, timeout: float = 20.0) -> None:
    try:
        await asyncio.wait_for(event.wait(), timeout)
    except TimeoutError:
        raise AssertionError(f"timed out waiting for {what}") from None


async def start_run(
    client: Client, queue: str, spec: HarnessSpec, run_id: uuid.UUID | None = None
) -> WorkflowHandle:
    return await client.start_workflow(
        HarnessWorkflow.run,
        RunInput(run_id=str(run_id or uuid.uuid4()), spec=spec),
        id=f"run-{uuid.uuid4()}",
        task_queue=queue,
    )


THREE_STEPS = HarnessSpec(
    name="three-step",
    steps=[
        StepSpec(position=0, instructions="One."),
        StepSpec(position=1, instructions="Two."),
        StepSpec(position=2, instructions="Three."),
    ],
)


async def test_completed_model_calls_are_not_re_executed_after_a_crash():
    model = GatedModel(
        inner=ScriptedModel(
            script=[
                ModelResponse(content="did one"),
                ModelResponse(content="did two"),
                ModelResponse(content="did three"),
            ]
        ),
        block_at_call=3,
    )
    tools = FakeToolRegistry()

    async with await WorkflowEnvironment.start_local() as env:
        queue = f"durability-{uuid.uuid4()}"
        first = asyncio.create_task(make_worker(env.client, queue, model, tools).run())
        handle = await start_run(env.client, queue, THREE_STEPS)

        await wait_for(model.reached, "the third model call")
        assert model.call_count == 2, "steps one and two should have completed"
        await crash(first)

        model.release.set()
        second = asyncio.create_task(make_worker(env.client, queue, model, tools).run())
        result = await asyncio.wait_for(handle.result(), 30)
        await crash(second)

    # The whole point. Three calls total, not six: the first two were replayed from the event
    # history rather than re-executed, even though a different worker finished the run.
    assert model.call_count == 3
    assert result.final_summary == "did three"
    assert [s.summary for s in result.steps] == ["did one", "did two", "did three"]


async def test_a_completed_tool_side_effect_is_not_repeated_after_a_crash():
    call = ToolCall(id="c1", name="filesystem__write_file", arguments={"path": "report.md"})
    model = GatedModel(
        inner=ScriptedModel(
            script=[
                ModelResponse(tool_calls=[call]),
                ModelResponse(content="wrote it"),
            ]
        ),
        block_at_call=2,
    )
    tools = FakeToolRegistry(schemas={"filesystem": [WRITE_FILE]})
    spec = HarnessSpec(
        name="writer",
        steps=[StepSpec(position=0, instructions="Write.", tool_servers=["filesystem"])],
    )

    async with await WorkflowEnvironment.start_local() as env:
        queue = f"durability-{uuid.uuid4()}"
        first = asyncio.create_task(make_worker(env.client, queue, model, tools).run())
        handle = await start_run(env.client, queue, spec)

        await wait_for(model.reached, "the model call after the tool ran")
        assert tools.count("write_file") == 1
        await crash(first)

        model.release.set()
        second = asyncio.create_task(make_worker(env.client, queue, model, tools).run())
        result = await asyncio.wait_for(handle.result(), 30)
        await crash(second)

    # The file was written once, by a worker that no longer exists, and the replacement worker
    # did not write it again — the result came back from the event history.
    assert tools.count("write_file") == 1
    assert result.final_summary == "wrote it"


async def test_a_tool_interrupted_mid_call_runs_again_which_is_at_least_once():
    call = ToolCall(id="c1", name="filesystem__write_file", arguments={"path": "report.md"})
    model = ScriptedModel(
        script=[ModelResponse(tool_calls=[call]), ModelResponse(content="wrote it")]
    )
    tools = GatedTools(
        inner=FakeToolRegistry(schemas={"filesystem": [WRITE_FILE]}), block_at_call=1
    )
    spec = HarnessSpec(
        name="writer",
        steps=[StepSpec(position=0, instructions="Write.", tool_servers=["filesystem"])],
    )

    async with await WorkflowEnvironment.start_local() as env:
        queue = f"durability-{uuid.uuid4()}"
        first = asyncio.create_task(make_worker(env.client, queue, model, tools).run())
        handle = await start_run(env.client, queue, spec)

        await wait_for(tools.reached, "the tool call to start")
        assert tools.count("write_file") == 1
        await crash(first)

        tools.release.set()
        second = asyncio.create_task(make_worker(env.client, queue, model, tools).run())
        result = await asyncio.wait_for(handle.result(), 30)
        await crash(second)

    # Documents the guarantee honestly: the write happened, then the worker died before Temporal
    # recorded the result, so the activity is retried and the write happens a SECOND time.
    # Temporal is at-least-once, not exactly-once. The crash here lands in the one window an
    # idempotency key cannot close — before the invocation was recorded. The test below covers
    # the window it can.
    assert tools.count("write_file") == 2
    assert result.final_summary == "wrote it"


async def test_recorded_history_replays_against_the_workflow_without_diverging():
    model = ScriptedModel(
        script=[
            ModelResponse(content="did one"),
            ModelResponse(content="did two"),
            ModelResponse(content="did three"),
        ]
    )

    async with await WorkflowEnvironment.start_local() as env:
        queue = f"durability-{uuid.uuid4()}"
        async with make_worker(env.client, queue, model, FakeToolRegistry()):
            handle = await start_run(env.client, queue, THREE_STEPS)
            await asyncio.wait_for(handle.result(), 30)
        history = await handle.fetch_history()

    # Catches non-determinism the crash tests cannot: replaying a real history against the
    # current workflow code fails if the code would now take a different path. This is the check
    # to run before deploying a workflow change while runs are still in flight.
    await Replayer(workflows=[HarnessWorkflow]).replay_workflow(history)


async def test_the_gate_itself_actually_blocks():
    # Guards the other tests: if the gate silently let calls through, they would pass by
    # accident and prove nothing.
    model = GatedModel(inner=ScriptedModel(script=[ModelResponse()]), block_at_call=1)
    task = asyncio.create_task(model.complete([], []))
    await wait_for(model.reached, "the gate")

    await asyncio.sleep(0.05)
    assert not task.done()
    assert model.call_count == 0

    model.release.set()
    await asyncio.wait_for(task, 5)
    assert model.call_count == 1


@dataclass
class GatedProjection:
    # Writes to Postgres for real, then blocks on a chosen seq so the worker can be killed with
    # that event's acknowledgement still in flight. Temporal cannot know the row landed, so it
    # retries the activity — which is exactly the at-least-once case the upsert exists for.
    inner: RunProjection
    block_at_seq: int
    reached: asyncio.Event = field(default_factory=asyncio.Event)
    release: asyncio.Event = field(default_factory=asyncio.Event)
    attempts: list[int] = field(default_factory=list)

    async def record(
        self,
        run_id: uuid.UUID,
        seq: int,
        kind: str,
        step_position: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        await self.inner.record(run_id, seq, kind, step_position, payload)
        self.attempts.append(seq)
        if seq == self.block_at_seq and not self.reached.is_set():
            self.reached.set()
            await self.release.wait()


async def test_an_event_written_twice_after_a_crash_leaves_one_row(sessions, run_id):
    model = ScriptedModel(
        script=[ModelResponse(content="did one"), ModelResponse(content="did two")]
    )
    tools = FakeToolRegistry()
    events = GatedProjection(inner=RunProjection(sessions), block_at_seq=3)
    spec = HarnessSpec(
        name="two-step",
        steps=[
            StepSpec(position=0, instructions="One."),
            StepSpec(position=1, instructions="Two."),
        ],
    )

    async with await WorkflowEnvironment.start_local() as env:
        queue = f"durability-{uuid.uuid4()}"
        first = asyncio.create_task(make_worker(env.client, queue, model, tools, events).run())
        handle = await start_run(env.client, queue, spec, run_id)

        await wait_for(events.reached, "the third event write")
        await crash(first)

        events.release.set()
        second = asyncio.create_task(make_worker(env.client, queue, model, tools, events).run())
        await asyncio.wait_for(handle.result(), 60)
        await crash(second)

    # The retry really happened — otherwise this test would prove nothing about idempotency.
    assert events.attempts.count(3) == 2

    async with sessions() as session:
        rows = list(
            (
                await session.execute(
                    select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.seq)
                )
            ).scalars()
        )

    seqs = [r.seq for r in rows]
    assert seqs == sorted(set(seqs)), "a duplicate event survived into the timeline"
    assert seqs == list(range(1, len(seqs) + 1)), "the timeline has a gap"
    assert [r.kind for r in rows][:3] == ["run.started", "step.started", "model.responded"]
    assert rows[-1].kind == "run.finished"


async def test_a_run_that_outgrows_its_history_continues_as_new_without_redoing_work(
    sessions, run_id
):
    model = ScriptedModel(
        script=[
            ModelResponse(content="did one"),
            ModelResponse(content="did two"),
            ModelResponse(content="did three"),
        ]
    )
    events = RunProjection(sessions)

    async with await WorkflowEnvironment.start_local() as env:
        queue = f"durability-{uuid.uuid4()}"
        async with make_worker(env.client, queue, model, FakeToolRegistry(), events):
            handle = await env.client.start_workflow(
                HarnessWorkflow.run,
                # Low enough that every step ends over budget, so the three steps run as three
                # separate executions instead of one.
                RunInput(run_id=str(run_id), spec=THREE_STEPS, max_history_events=10),
                id=f"run-{uuid.uuid4()}",
                task_queue=queue,
            )
            first_execution = handle.first_execution_run_id
            result = await asyncio.wait_for(handle.result(), 60)
            described = await handle.describe()

    # A fresh history was started mid-run, which is the whole point, and the workflow id the API
    # holds still resolves to it — signals and queries keep working across the boundary.
    assert described.run_id != first_execution

    # Each step ran exactly once. Nothing was re-executed to rebuild the state the new execution
    # started from, because that state was handed over rather than replayed.
    assert model.call_count == 3
    assert [s.summary for s in result.steps] == ["did one", "did two", "did three"]
    assert result.final_summary == "did three"

    async with sessions() as session:
        rows = list(
            (
                await session.execute(
                    select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.seq)
                )
            ).scalars()
        )

    # One continuous timeline across three histories: seq keeps counting, so the UI sees a single
    # run and never a duplicate or a gap.
    assert [r.seq for r in rows] == list(range(1, len(rows) + 1))
    assert [r.kind for r in rows].count("run.started") == 1
    assert [r.kind for r in rows].count("run.continued") == 2
    assert rows[-1].kind == "run.finished"


@dataclass
class GatedInvocations:
    # Records the invocation for real, then blocks. The crash therefore lands after the tool ran
    # AND after that fact was durably written — the window an idempotency key exists to close.
    inner: ToolInvocationStore
    reached: asyncio.Event = field(default_factory=asyncio.Event)
    release: asyncio.Event = field(default_factory=asyncio.Event)

    async def lookup(self, key: str) -> ToolResult | None:
        return await self.inner.lookup(key)

    async def record(self, key: str, run_id: uuid.UUID, name: str, result: ToolResult) -> None:
        await self.inner.record(key, run_id, name, result)
        if not self.reached.is_set():
            self.reached.set()
            await self.release.wait()


async def test_an_idempotency_key_suppresses_a_tool_call_repeated_after_a_crash(sessions, run_id):
    call = ToolCall(id="c1", name="filesystem__write_file", arguments={"path": "report.md"})
    model = ScriptedModel(
        script=[ModelResponse(tool_calls=[call]), ModelResponse(content="wrote it")]
    )
    tools = FakeToolRegistry(schemas={"filesystem": [WRITE_FILE]})
    invocations = GatedInvocations(inner=ToolInvocationStore(sessions))
    spec = HarnessSpec(
        name="writer",
        steps=[StepSpec(position=0, instructions="Write.", tool_servers=["filesystem"])],
    )

    async with await WorkflowEnvironment.start_local() as env:
        queue = f"durability-{uuid.uuid4()}"
        first = asyncio.create_task(
            make_worker(env.client, queue, model, tools, invocations=invocations).run()
        )
        handle = await start_run(env.client, queue, spec, run_id)

        await wait_for(invocations.reached, "the invocation to be recorded")
        assert tools.count("write_file") == 1
        await crash(first)

        invocations.release.set()
        second = asyncio.create_task(
            make_worker(env.client, queue, model, tools, invocations=invocations).run()
        )
        result = await asyncio.wait_for(handle.result(), 60)
        await crash(second)

    # The activity ran twice — Temporal never learned the first attempt succeeded — but the second
    # attempt found the recorded invocation and returned it instead of writing the file again.
    assert tools.count("write_file") == 1
    assert result.final_summary == "wrote it"


async def test_the_owner_survives_a_continue_as_new(sessions, run_id):
    # The hand-over rebuilds RunInput field by field, so an owner dropped there would only show up
    # on runs long enough to continue — and then as an empty credential, not an error.
    owner = str(uuid.uuid4())
    call = ToolCall(id="c1", name="filesystem__write_file", arguments={"path": "report.md"})
    model = ScriptedModel(
        script=[
            ModelResponse(content="did one"),
            ModelResponse(tool_calls=[call]),
            ModelResponse(content="did two"),
        ]
    )
    tools = FakeToolRegistry(schemas={"filesystem": [WRITE_FILE]})
    spec = HarnessSpec(
        name="two-step",
        steps=[
            StepSpec(position=0, instructions="One."),
            StepSpec(position=1, instructions="Two.", tool_servers=["filesystem"]),
        ],
    )

    async with await WorkflowEnvironment.start_local() as env:
        queue = f"durability-{uuid.uuid4()}"
        async with make_worker(env.client, queue, model, tools, RunProjection(sessions)):
            handle = await env.client.start_workflow(
                HarnessWorkflow.run,
                RunInput(run_id=str(run_id), spec=spec, owner_id=owner, max_history_events=10),
                id=f"run-{uuid.uuid4()}",
                task_queue=queue,
            )
            first_execution = handle.first_execution_run_id
            await asyncio.wait_for(handle.result(), 60)
            described = await handle.describe()

    assert described.run_id != first_execution, "the run never continued as new"

    # The tool call happens in the second step, which runs in the fresh execution.
    assert [i.owner_id for i in tools.invocations] == [owner]
    assert [i.run_id for i in tools.invocations] == [str(run_id)]


async def test_two_owners_can_be_shown_different_tools(sessions):
    # The fake's per-owner schemas exist for this: the registry is what decides, and a run only
    # ever sees the list belonging to whoever launched it.
    alice, bob = str(uuid.uuid4()), str(uuid.uuid4())
    tools = FakeToolRegistry(
        schemas_by_owner={alice: {"filesystem": [WRITE_FILE]}, bob: {"filesystem": []}}
    )
    spec = HarnessSpec(
        name="writer",
        steps=[StepSpec(position=0, instructions="Write.", tool_servers=["filesystem"])],
    )

    async with await WorkflowEnvironment.start_local() as env:
        queue = f"durability-{uuid.uuid4()}"
        seen: dict[str, list[dict[str, Any]]] = {}

        for owner in (alice, bob):
            model = ScriptedModel(script=[ModelResponse(content="done")])
            async with make_worker(env.client, queue, model, tools):
                handle = await env.client.start_workflow(
                    HarnessWorkflow.run,
                    RunInput(run_id=str(uuid.uuid4()), spec=spec, owner_id=owner),
                    id=f"run-{uuid.uuid4()}",
                    task_queue=queue,
                )
                await asyncio.wait_for(handle.result(), 60)
            seen[owner] = model.calls[0].tools

    assert [t["function"]["name"] for t in seen[alice]] == ["filesystem__write_file"]
    assert seen[bob] == []
