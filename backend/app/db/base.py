import uuid
from typing import Any, Protocol

from app.domain.types import ToolResult


class EventSink(Protocol):
    async def record(
        self,
        run_id: uuid.UUID,
        seq: int,
        kind: str,
        step_position: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None: ...


class InvocationStore(Protocol):
    async def lookup(self, key: str) -> "ToolResult | None": ...

    async def record(
        self, key: str, run_id: uuid.UUID, name: str, result: "ToolResult"
    ) -> None: ...
