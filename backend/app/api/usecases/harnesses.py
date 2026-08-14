import uuid

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import HarnessIn, HarnessOut
from app.db.models import Harness, HarnessStep

# What the API actually does, independent of how it was called. Routes know about paths and status
# codes; nothing here does, beyond raising the error cases the transport maps.
#
# Every read is filtered by owner and a miss is a 404, never a 403: a 403 would confirm that the row
# exists, which is the one thing another user must not learn.

NAME_TAKEN = "a harness with that name exists"


def to_steps(payload: HarnessIn) -> list[HarnessStep]:
    return [
        HarnessStep(
            position=i,
            instructions=s.instructions,
            tool_servers=list(s.tool_servers),
            max_turns=s.max_turns,
        )
        for i, s in enumerate(payload.steps)
    ]


async def load_harness(
    session: AsyncSession, owner_id: uuid.UUID, harness_id: uuid.UUID
) -> Harness:
    harness = await session.get(Harness, harness_id)
    if harness is None or harness.owner_id != owner_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "harness not found")
    return harness


async def list_harnesses(session: AsyncSession, owner_id: uuid.UUID) -> list[HarnessOut]:
    rows = await session.execute(
        select(Harness).where(Harness.owner_id == owner_id).order_by(Harness.created_at.desc())
    )
    return [HarnessOut.model_validate(h) for h in rows.scalars()]


async def get_harness(
    session: AsyncSession, owner_id: uuid.UUID, harness_id: uuid.UUID
) -> HarnessOut:
    return HarnessOut.model_validate(await load_harness(session, owner_id, harness_id))


async def create_harness(
    session: AsyncSession, owner_id: uuid.UUID, payload: HarnessIn
) -> HarnessOut:
    harness = Harness(
        owner_id=owner_id,
        name=payload.name,
        description=payload.description,
        model=payload.model,
        steps=to_steps(payload),
    )
    session.add(harness)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, NAME_TAKEN) from None
    return HarnessOut.model_validate(harness)


async def update_harness(
    session: AsyncSession, owner_id: uuid.UUID, harness_id: uuid.UUID, payload: HarnessIn
) -> HarnessOut:
    harness = await load_harness(session, owner_id, harness_id)
    harness.name = payload.name
    harness.description = payload.description
    harness.model = payload.model

    # Steps are replaced wholesale rather than diffed. Runs hold a frozen snapshot of the harness
    # they started with, so nothing in flight is disturbed by rewriting these rows.
    #
    # The deletes have to reach the database before the inserts: both sets of rows carry position
    # 0, 1, 2 and would collide on the (harness_id, position) constraint in a single flush.
    harness.steps.clear()
    await session.flush()
    harness.steps = to_steps(payload)

    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, NAME_TAKEN) from None

    # updated_at is computed by the database on update, so the in-memory object is stale until it
    # is read back. Serialising without this triggers lazy IO where none is allowed.
    await session.refresh(harness)
    return HarnessOut.model_validate(harness)


async def delete_harness(session: AsyncSession, owner_id: uuid.UUID, harness_id: uuid.UUID) -> None:
    harness = await load_harness(session, owner_id, harness_id)
    await session.delete(harness)
    await session.commit()
