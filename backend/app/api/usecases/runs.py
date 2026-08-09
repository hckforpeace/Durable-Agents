import uuid
from dataclasses import asdict
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import Client

from app.api.schemas import RunEventOut, RunLaunchIn, RunOut
from app.api.usecases.harnesses import load_harness
from app.core.config import settings
from app.db.models import Harness, Run, RunEvent, RunStatus
from app.domain.types import HarnessSpec, StepSpec
from app.temporal.io import RunInput
from app.temporal.workflows import HarnessWorkflow


def to_spec(harness: Harness) -> HarnessSpec:
    return HarnessSpec(
        name=harness.name,
        description=harness.description,
        model=harness.model,
        steps=[
            StepSpec(
                position=s.position,
                instructions=s.instructions,
                tool_servers=list(s.tool_servers),
                max_turns=s.max_turns,
            )
            for s in harness.steps
        ],
    )


async def launch_run(
    session: AsyncSession, client: Client, harness_id: uuid.UUID, payload: RunLaunchIn
) -> RunOut:
    harness = await load_harness(session, harness_id)
    spec = to_spec(harness)

    run = Run(
        harness_id=harness.id,
        harness_snapshot=asdict(spec),
        workflow_id="",
        params=dict(payload.params),
        status=RunStatus.PENDING,
    )
    session.add(run)
    await session.flush()
    # The workflow id is derived from the run id, so a retried launch cannot start a second
    # execution for the same row: Temporal rejects a duplicate id while one is running.
    run.workflow_id = f"run-{run.id}"
    # Committed before the workflow starts. record_event writes against this row from the first
    # moment of execution, and a foreign key to a row inside an uncommitted transaction would fail.
    await session.commit()

    try:
        handle = await client.start_workflow(
            HarnessWorkflow.run,
            RunInput(run_id=str(run.id), spec=spec, params=dict(payload.params)),
            id=run.workflow_id,
            task_queue=settings.temporal_task_queue,
        )
    except Exception as exc:
        # The row exists but nothing is executing, so it must not sit in pending forever.
        run.status = RunStatus.FAILED
        run.error = f"could not start the workflow: {exc}"
        run.ended_at = datetime.now(UTC)
        await session.commit()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, run.error) from None

    run.temporal_run_id = handle.first_execution_run_id
    run.status = RunStatus.RUNNING
    run.started_at = datetime.now(UTC)
    await session.commit()
    return RunOut.model_validate(run)


async def get_run(session: AsyncSession, run_id: uuid.UUID) -> RunOut:
    run = await session.get(Run, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "run not found")
    return RunOut.model_validate(run)


async def list_runs(session: AsyncSession) -> list[RunOut]:
    rows = await session.execute(select(Run).order_by(Run.created_at.desc()))
    return [RunOut.model_validate(r) for r in rows.scalars()]


# The UI polls this with the highest seq it has seen. Because seq is dense and assigned by the
# workflow, `> after` is both the "what is new" query and the guarantee that nothing is missed:
# a client that sleeps through fifty events still resumes exactly where it left off.
async def list_run_events(
    session: AsyncSession, run_id: uuid.UUID, after: int = 0, limit: int = 200
) -> list[RunEventOut]:
    await get_run(session, run_id)
    rows = await session.execute(
        select(RunEvent)
        .where(RunEvent.run_id == run_id, RunEvent.seq > after)
        .order_by(RunEvent.seq)
        .limit(limit)
    )
    return [RunEventOut.model_validate(e) for e in rows.scalars()]
