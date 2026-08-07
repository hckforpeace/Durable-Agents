from typing import Any, Protocol

from app.domain.types import Message, ModelResponse


class Model(Protocol):
    async def complete(
        self, messages: list[Message], tools: list[dict[str, Any]], model: str | None = None
    ) -> ModelResponse: ...
