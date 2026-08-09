import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Run, RunEvent, RunStatus


@dataclass
class RunProjection:
    sessions: async_sessionmaker[AsyncSession]

    # The write is DO NOTHING rather than DO UPDATE because a repeat is never new information: seq
    # comes from the workflow, so a replayed or retried event carries byte-identical values to the
    # row already there. Updating would only churn the row and lose its original created_at.
    async def record(
        self,
        run_id: uuid.UUID,
        seq: int,
        kind: str,
        step_position: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        stmt = (
            insert(RunEvent)
            .values(
                run_id=run_id,
                seq=seq,
                kind=kind,
                step_position=step_position,
                payload=payload or {},
            )
            .on_conflict_do_nothing(index_elements=["run_id", "seq"])
        )
        async with self.sessions() as session, session.begin():
            await session.execute(stmt)
            # The run row is part of the same read model, so the terminal transition belongs here
            # rather than in a second activity. Writing it twice is harmless: the values do not
            # depend on when it runs, only on the event having happened.
            if kind == "run.finished":
                await session.execute(
                    update(Run)
                    .where(Run.id == run_id)
                    .values(status=RunStatus.COMPLETED, ended_at=func.now())
                )
