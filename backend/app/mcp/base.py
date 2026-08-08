from typing import Any, Protocol

from app.domain.types import ToolResult, ToolSchema


class ToolRegistry(Protocol):
    async def list_tools(self, servers: list[str]) -> dict[str, list[ToolSchema]]: ...

    async def call(
        self, server: str, tool: str, arguments: dict[str, Any], call_id: str
    ) -> ToolResult: ...
