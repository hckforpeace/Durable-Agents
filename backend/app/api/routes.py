import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.client import Client

from app.api import usecases
from app.api.schemas import HarnessIn, HarnessOut, RunEventOut, RunLaunchIn, RunOut
from app.core.db import get_session
from app.core.temporal import get_client

# Registration only: path, method, status code, response shape. Everything a route does lives in
# usecases, which knows nothing about HTTP and can be called from a test or a script directly.

Session = Annotated[AsyncSession, Depends(get_session)]
Temporal = Annotated[Client, Depends(get_client)]

router = APIRouter(prefix="/harnesses", tags=["harnesses"])


@router.get("", response_model=list[HarnessOut])
async def list_harnesses(session: Session) -> list[HarnessOut]:
    return await usecases.list_harnesses(session)


@router.post("", response_model=HarnessOut, status_code=status.HTTP_201_CREATED)
async def create_harness(payload: HarnessIn, session: Session) -> HarnessOut:
    return await usecases.create_harness(session, payload)


@router.get("/{harness_id}", response_model=HarnessOut)
async def get_harness(harness_id: uuid.UUID, session: Session) -> HarnessOut:
    return await usecases.get_harness(session, harness_id)


@router.put("/{harness_id}", response_model=HarnessOut)
async def update_harness(harness_id: uuid.UUID, payload: HarnessIn, session: Session) -> HarnessOut:
    return await usecases.update_harness(session, harness_id, payload)


@router.delete("/{harness_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_harness(harness_id: uuid.UUID, session: Session) -> None:
    await usecases.delete_harness(session, harness_id)


runs = APIRouter(prefix="/runs", tags=["runs"])


@router.post("/{harness_id}/runs", response_model=RunOut, status_code=status.HTTP_201_CREATED)
async def launch_run(
    harness_id: uuid.UUID, payload: RunLaunchIn, session: Session, client: Temporal
) -> RunOut:
    return await usecases.launch_run(session, client, harness_id, payload)


@runs.get("", response_model=list[RunOut])
async def list_runs(session: Session) -> list[RunOut]:
    return await usecases.list_runs(session)


@runs.get("/{run_id}", response_model=RunOut)
async def get_run(run_id: uuid.UUID, session: Session) -> RunOut:
    return await usecases.get_run(session, run_id)


@runs.get("/{run_id}/events", response_model=list[RunEventOut])
async def list_run_events(
    run_id: uuid.UUID,
    session: Session,
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[RunEventOut]:
    return await usecases.list_run_events(session, run_id, after, limit)
