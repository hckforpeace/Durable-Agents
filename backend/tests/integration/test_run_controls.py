import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Any

import pytest
from sqlalchemy import select
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from app.core.config import settings
from app.core.temporal import get_client
from app.db.fake import FakeInvocationStore
from app.db.models import RunEvent, RunStatus
from app.db.projection import RunProjection
from app.domain.types import Message, ModelResponse
from app.llm.scripted import ScriptedModel
from app.main import app
from app.mcp.fake import FakeToolRegistry
from app.temporal.activities import Activities
from app.temporal.workflows import HarnessWorkflow

pytestmark = pytest.mark.integration

HARNESS = {
    "name": "three step",
    "steps": [
        {"instructions": "One."},
        {"instructions": "Two."},
        {"instructions": "Three."},
    ],
}


@dataclass
class GatedModel:
    # Blocks on a chosen call so the run is provably still executing when the pause is sent.
    inner: ScriptedModel
    block_at_call: int
    reached: asyncio.Event = field(default_factory=asyncio.Event)
    release: asyncio.Event = field(default_factory=asyncio.Event)

    async def complete(
        self, messages: list[Message], tools: list[dict[str, Any]], model: str | None = None
    ) -> ModelResponse:
        response = await self.inner.complete(messages, tools, model)
        if self.inner.call_count == self.block_at_call:
            self.reached.set()
            await self.release.wait()
        return response


def worker_for(env, activities: Activities) -> Worker:
    return Worker(
        env.client,
        task_queue=settings.temporal_task_queue,
        workflows=[HarnessWorkflow],
        activities=[
            activities.list_tools,
            activities.call_model,
            activities.call_tool,
            activities.record_event,
        ],
    )


async def events_for(sessions, run_id: str) -> list[RunEvent]:
    async with sessions() as session:
        rows = await session.execute(
            select(RunEvent).where(RunEvent.run_id == uuid.UUID(run_id)).order_by(RunEvent.seq)
        )
        return list(rows.scalars())


async def test_a_paused_run_stops_between_turns_and_resumes_where_it_stopped(client, sessions):
    harness = (await client.post("/harnesses", json=HARNESS)).json()
    model = GatedModel(
        inner=ScriptedModel(
            script=[
                ModelResponse(content="did one"),
                ModelResponse(content="did two"),
                ModelResponse(content="did three"),
            ]
        ),
        block_at_call=1,
    )
    activities = Activities(
        model=model,
        tools=FakeToolRegistry(),
        events=RunProjection(sessions),
        invocations=FakeInvocationStore(),
    )

    async with await WorkflowEnvironment.start_local() as env:
        app.dependency_overrides[get_client] = lambda: env.client
        async with worker_for(env, activities):
            run = (await client.post(f"/harnesses/{harness['id']}/runs", json={})).json()

            # Pause while the first model call is still in flight, so the gate is what proves the
            # run had not simply finished before the signal arrived.
            await asyncio.wait_for(model.reached.wait(), 20)
            paused = await client.post(f"/runs/{run['id']}/pause")
            assert paused.status_code == 200
            assert paused.json()["status"] == RunStatus.PAUSED
            model.release.set()

            handle = env.client.get_workflow_handle(run["workflow_id"])

            async def paused_in_timeline() -> bool:
                return any(e.kind == "run.paused" for e in await events_for(sessions, run["id"]))

            while not await paused_in_timeline():
                await asyncio.sleep(0.1)

            # Still holding: the in-flight activity finished, but no further turn was taken.
            assert await handle.query(HarnessWorkflow.is_paused)
            assert model.inner.call_count == 1

            resumed = await client.post(f"/runs/{run['id']}/resume")
            assert resumed.json()["status"] == RunStatus.RUNNING

            await asyncio.wait_for(handle.result(), 30)

    kinds = [e.kind for e in await events_for(sessions, run["id"])]
    assert "run.paused" in kinds and "run.resumed" in kinds
    assert kinds[-1] == "run.finished"
    # Resumed rather than restarted: three model calls for three steps, not six.
    assert model.inner.call_count == 3

    finished = (await client.get(f"/runs/{run['id']}")).json()
    assert finished["status"] == RunStatus.COMPLETED


async def test_a_cancelled_run_ends_and_cannot_be_controlled_again(client, sessions):
    harness = (await client.post("/harnesses", json=HARNESS)).json()
    model = GatedModel(
        inner=ScriptedModel(
            script=[
                ModelResponse(content="did one"),
                ModelResponse(content="did two"),
                ModelResponse(content="did three"),
            ]
        ),
        block_at_call=1,
    )
    activities = Activities(
        model=model,
        tools=FakeToolRegistry(),
        events=RunProjection(sessions),
        invocations=FakeInvocationStore(),
    )

    async with await WorkflowEnvironment.start_local() as env:
        app.dependency_overrides[get_client] = lambda: env.client
        async with worker_for(env, activities):
            run = (await client.post(f"/harnesses/{harness['id']}/runs", json={})).json()
            await asyncio.wait_for(model.reached.wait(), 20)

            cancelled = await client.post(f"/runs/{run['id']}/cancel")
            assert cancelled.status_code == 200
            assert cancelled.json()["status"] == RunStatus.CANCELLED
            assert cancelled.json()["ended_at"] is not None
            model.release.set()

            # A terminal run rejects further control rather than signalling a dead workflow.
            assert (await client.post(f"/runs/{run['id']}/pause")).status_code == 409
            assert (await client.post(f"/runs/{run['id']}/resume")).status_code == 409


async def test_controlling_an_unknown_run_is_not_found(client):
    app.dependency_overrides[get_client] = lambda: None
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await client.post(f"/runs/{missing}/pause")).status_code == 404
