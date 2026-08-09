import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import usecases
from app.api.schemas import HarnessIn, HarnessOut
from app.core.db import get_session

# Registration only: path, method, status code, response shape. Everything a route does lives in
# usecases, which knows nothing about HTTP and can be called from a test or a script directly.

Session = Annotated[AsyncSession, Depends(get_session)]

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
