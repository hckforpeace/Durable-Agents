import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import ToolInvocation
from app.domain.types import ToolResult


@dataclass
class ToolInvocationStore:
    sessions: async_sessionmaker[AsyncSession]

    async def lookup(self, key: str) -> ToolResult | None:
        async with self.sessions() as session:
            row = (
                await session.execute(select(ToolInvocation).where(ToolInvocation.key == key))
            ).scalar_one_or_none()
        if row is None:
            return None
        return ToolResult(
            tool_call_id=row.key.rsplit(":", 1)[-1], content=row.content, is_error=row.is_error
        )

    async def record(self, key: str, run_id: uuid.UUID, name: str, result: ToolResult) -> None:
        stmt = (
            insert(ToolInvocation)
            .values(
                run_id=run_id,
                key=key,
                tool_call_id=result.tool_call_id,
                name=name,
                content=result.content,
                is_error=result.is_error,
            )
            .on_conflict_do_nothing(index_elements=["key"])
        )
        async with self.sessions() as session, session.begin():
            await session.execute(stmt)
