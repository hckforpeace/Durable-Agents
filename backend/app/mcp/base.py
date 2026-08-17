from typing import Any, Protocol

from app.domain.types import ToolResult, ToolSchema

# owner_id and run_id are on both methods because the registry is no longer necessarily local: a
# per-user server has to know whose credentials to run under, and which run is asking for them.
# Plain `str` rather than uuid.UUID — RunInput.run_id is already str for Temporal's payload
# converter, and one convention that is slightly untyped beats two that disagree.


class ToolRegistry(Protocol):
    async def list_tools(
        self, servers: list[str], run_id: str, owner_id: str
    ) -> dict[str, list[ToolSchema]]: ...

    async def call(
        self,
        server: str,
        tool: str,
        arguments: dict[str, Any],
        call_id: str,
        run_id: str,
        owner_id: str,
    ) -> ToolResult: ...
