import uuid
from typing import Any, Protocol


class EventSink(Protocol):
    async def record(
        self,
        run_id: uuid.UUID,
        seq: int,
        kind: str,
        step_position: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None: ...
