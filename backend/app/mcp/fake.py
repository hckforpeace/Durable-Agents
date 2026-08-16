from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.domain.types import ToolResult, ToolSchema

# The tool-side counterpart to ScriptedModel: a stub-and-spy standing in for MCP servers.
#
# `invocations` is the list a durability test reads to prove side effects happened once and only
# once. It survives worker restarts because the test keeps one registry instance and hands it to
# both workers.


@dataclass
class Invocation:
    server: str
    tool: str
    arguments: dict[str, Any]
    call_id: str
    run_id: str = ""
    owner_id: str = ""


@dataclass
class FakeToolRegistry:
    schemas: dict[str, list[ToolSchema]] = field(default_factory=dict)
    # server__tool -> handler. Anything not listed returns a generic ok, so tests only script the
    # calls they actually care about.
    handlers: dict[str, Callable[[dict[str, Any]], str]] = field(default_factory=dict)
    invocations: list[Invocation] = field(default_factory=list)
    # Per-owner overrides, so a test can assert two users are shown different tool lists. Without
    # this the fake cannot express the thing the gateway exists to guarantee.
    schemas_by_owner: dict[str, dict[str, list[ToolSchema]]] = field(default_factory=dict)

    def count(self, tool: str) -> int:
        return sum(1 for i in self.invocations if i.tool == tool)

    async def list_tools(
        self, servers: list[str], run_id: str = "", owner_id: str = ""
    ) -> dict[str, list[ToolSchema]]:
        schemas = self.schemas_by_owner.get(owner_id, self.schemas)
        return {s: schemas.get(s, []) for s in servers}

    async def call(
        self,
        server: str,
        tool: str,
        arguments: dict[str, Any],
        call_id: str,
        run_id: str = "",
        owner_id: str = "",
    ) -> ToolResult:
        self.invocations.append(
            Invocation(
                server=server,
                tool=tool,
                arguments=dict(arguments),
                call_id=call_id,
                run_id=run_id,
                owner_id=owner_id,
            )
        )
        handler = self.handlers.get(f"{server}__{tool}")
        if handler is None:
            return ToolResult(tool_call_id=call_id, content=f"ok: {tool}")
        try:
            return ToolResult(tool_call_id=call_id, content=handler(arguments))
        except Exception as exc:
            return ToolResult(tool_call_id=call_id, content=str(exc), is_error=True)
