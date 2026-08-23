import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.routes.deps import Owner, Session, Temporal
from app.api.schemas import RunEventOut, RunLaunchIn, RunOut
from app.api.usecases import runs as usecases

router = APIRouter(prefix="/runs", tags=["runs"])

# Launching belongs to runs, but it is addressed under the harness it comes from, so it needs its
# own prefix rather than a second module.
launcher = APIRouter(prefix="/harnesses", tags=["runs"])


@launcher.post("/{harness_id}/runs", response_model=RunOut, status_code=status.HTTP_201_CREATED)
async def launch_run(
    harness_id: uuid.UUID,
    payload: RunLaunchIn,
    session: Session,
    client: Temporal,
    owner: Owner,
) -> RunOut:
    return await usecases.launch_run(session, client, owner, harness_id, payload)


@launcher.get("/{harness_id}/runs", response_model=list[RunOut])
async def list_harness_runs(
    harness_id: uuid.UUID, session: Session, owner: Owner
) -> list[RunOut]:
    return await usecases.list_harness_runs(session, owner, harness_id)


@router.get("", response_model=list[RunOut])
async def list_runs(session: Session, owner: Owner) -> list[RunOut]:
    return await usecases.list_runs(session, owner)


@router.get("/{run_id}", response_model=RunOut)
async def get_run(run_id: uuid.UUID, session: Session, owner: Owner) -> RunOut:
    return await usecases.get_run(session, owner, run_id)


@router.get("/{run_id}/events", response_model=list[RunEventOut])
async def list_run_events(
    run_id: uuid.UUID,
    session: Session,
    owner: Owner,
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[RunEventOut]:
    return await usecases.list_run_events(session, owner, run_id, after, limit)


@router.post("/{run_id}/pause", response_model=RunOut)
async def pause_run(run_id: uuid.UUID, session: Session, client: Temporal, owner: Owner) -> RunOut:
    return await usecases.control_run(session, client, owner, run_id, "pause")


@router.post("/{run_id}/resume", response_model=RunOut)
async def resume_run(run_id: uuid.UUID, session: Session, client: Temporal, owner: Owner) -> RunOut:
    return await usecases.control_run(session, client, owner, run_id, "resume")


@router.post("/{run_id}/cancel", response_model=RunOut)
async def cancel_run(run_id: uuid.UUID, session: Session, client: Temporal, owner: Owner) -> RunOut:
    return await usecases.control_run(session, client, owner, run_id, "cancel")
