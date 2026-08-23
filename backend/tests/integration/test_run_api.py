import asyncio
import uuid

import pytest
from sqlalchemy import select
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from app.core.config import settings
from app.core.temporal import get_client
from app.db.fake import FakeInvocationStore
from app.db.models import RunEvent, RunStatus
from app.db.projection import RunProjection
from app.domain.types import ModelResponse
from app.llm.scripted import ScriptedModel
from app.main import app
from app.mcp.fake import FakeToolRegistry
from app.temporal.activities import Activities
from app.temporal.workflows import HarnessWorkflow

pytestmark = pytest.mark.integration

HARNESS = {
    "name": "two step",
    "steps": [{"instructions": "One."}, {"instructions": "Two."}],
}


class DeadTemporal:
    async def start_workflow(self, *args, **kwargs):
        raise ConnectionError("temporal is unreachable")


async def test_launching_a_run_starts_the_workflow_and_projects_its_timeline(client, sessions):
    harness = (await client.post("/harnesses", json=HARNESS)).json()

    model = ScriptedModel(
        script=[ModelResponse(content="did one"), ModelResponse(content="did two")]
    )
    activities = Activities(
        model=model,
        tools=FakeToolRegistry(),
        events=RunProjection(sessions),
        invocations=FakeInvocationStore(),
    )

    async with await WorkflowEnvironment.start_time_skipping() as env:
        app.dependency_overrides[get_client] = lambda: env.client
        async with Worker(
            env.client,
            task_queue=settings.temporal_task_queue,
            workflows=[HarnessWorkflow],
            activities=[
                activities.list_tools,
                activities.call_model,
                activities.call_tool,
                activities.record_event,
            ],
        ):
            launched = await client.post(f"/harnesses/{harness['id']}/runs", json={"params": {}})
            assert launched.status_code == 201

            run = launched.json()
            assert run["status"] == RunStatus.RUNNING
            # Derived from the run id, so a retried launch cannot start a second execution.
            assert run["workflow_id"] == f"run-{run['id']}"

            handle = env.client.get_workflow_handle(run["workflow_id"])
            await asyncio.wait_for(handle.result(), 30)

    async with sessions() as session:
        events = list(
            (
                await session.execute(
                    select(RunEvent)
                    .where(RunEvent.run_id == uuid.UUID(run["id"]))
                    .order_by(RunEvent.seq)
                )
            ).scalars()
        )

    assert [e.kind for e in events][:2] == ["run.started", "step.started"]
    assert events[-1].kind == "run.finished"
    assert [e.seq for e in events] == list(range(1, len(events) + 1))

    finished = (await client.get(f"/runs/{run['id']}")).json()
    assert finished["status"] == RunStatus.COMPLETED
    assert finished["ended_at"] is not None


async def test_a_run_whose_workflow_cannot_start_is_marked_failed(client):
    harness = (await client.post("/harnesses", json=HARNESS)).json()
    app.dependency_overrides[get_client] = lambda: DeadTemporal()

    launched = await client.post(f"/harnesses/{harness['id']}/runs", json={"params": {}})
    assert launched.status_code == 502

    # The row was committed before the workflow start was attempted, so it must not be left
    # sitting in pending with nothing executing.
    runs = (await client.get("/runs")).json()
    assert len(runs) == 1
    assert runs[0]["status"] == RunStatus.FAILED
    assert "unreachable" in runs[0]["error"]


async def test_launching_against_an_unknown_harness_is_not_found(client):
    app.dependency_overrides[get_client] = lambda: DeadTemporal()
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await client.post(f"/harnesses/{missing}/runs", json={"params": {}})).status_code == 404


async def test_a_harness_lists_only_its_own_runs(client):
    app.dependency_overrides[get_client] = lambda: DeadTemporal()
    one = (await client.post("/harnesses", json=HARNESS)).json()
    two = (await client.post("/harnesses", json={**HARNESS, "name": "another"})).json()

    await client.post(f"/harnesses/{one['id']}/runs", json={"params": {}})
    await client.post(f"/harnesses/{one['id']}/runs", json={"params": {}})
    await client.post(f"/harnesses/{two['id']}/runs", json={"params": {}})

    runs = (await client.get(f"/harnesses/{one['id']}/runs")).json()
    assert len(runs) == 2
    assert {r["harness_id"] for r in runs} == {one["id"]}
    assert len((await client.get("/runs")).json()) == 3


async def test_listing_runs_of_an_unknown_harness_is_not_found(client):
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await client.get(f"/harnesses/{missing}/runs")).status_code == 404
