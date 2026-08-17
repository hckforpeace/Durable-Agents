from typing import Any

import httpx
import structlog

from app.core.config import settings
from app.domain.types import ToolResult, ToolSchema
from app.mcp.base import ToolRegistry

log = structlog.get_logger()

# The gateway answers a missing or dead mailbox with these, and neither is worth retrying: no amount
# of waiting reconnects an account. They become a tool error the model can read, the same treatment
# the gateway already gives a refused write tool. Everything else — 401, 5xx, a refused connection —
# escapes as an exception, because those are ours to fix and Temporal should keep trying.
NOT_RETRYABLE = {
    httpx.codes.NOT_FOUND: "no mailbox is connected to this account",
    httpx.codes.CONFLICT: "the mailbox connection is broken and needs reconnecting",
}

# A first call pays for an OAuth refresh and a Node process spawning, and a mailbox search over a
# large account is not fast either. Long enough to cover both; Temporal's activity timeout, not
# this, is what bounds the step.
TIMEOUT = httpx.Timeout(120.0, connect=5.0)


class GatewayToolRegistry:
    """Per-user MCP servers, reached over HTTP instead of spawned locally.

    The worker holds no mailbox credential and spawns no mailbox subprocess: it names a run and an
    owner, and the gateway decides — from the run row, not from what we claim — whose mail that is.
    """

    def __init__(self, base_url: str | None = None, token: str | None = None) -> None:
        self.base_url = (base_url or settings.gateway_url).rstrip("/")
        self.token = token if token is not None else settings.gateway_service_token
        self.client: httpx.AsyncClient | None = None

    async def start(self) -> None:
        self.client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=TIMEOUT,
            headers={"Authorization": f"Bearer {self.token}"},
        )

    async def stop(self) -> None:
        if self.client is not None:
            await self.client.aclose()
            self.client = None

    async def _post(self, path: str, body: dict[str, Any]) -> httpx.Response:
        if self.client is None:
            raise RuntimeError("gateway registry used before start()")
        response = await self.client.post(path, json=body)
        if response.status_code not in NOT_RETRYABLE:
            response.raise_for_status()
        return response

    async def list_tools(
        self, servers: list[str], run_id: str = "", owner_id: str = ""
    ) -> dict[str, list[ToolSchema]]:
        response = await self._post(
            "/internal/list-tools",
            {"servers": servers, "run_id": run_id, "owner_id": owner_id},
        )
        # A disconnected mailbox advertises no tools rather than failing the run. The step then
        # reports it could not read any mail, which is the truth and is recoverable by the user;
        # killing the whole run over one unavailable server is not.
        if response.status_code in NOT_RETRYABLE:
            log.warning("gateway.unavailable", servers=servers, status=response.status_code)
            return {name: [] for name in servers}

        payload = response.json()
        return {
            name: [ToolSchema(**schema) for schema in schemas] for name, schemas in payload.items()
        }

    async def call(
        self,
        server: str,
        tool: str,
        arguments: dict[str, Any],
        call_id: str,
        run_id: str = "",
        owner_id: str = "",
    ) -> ToolResult:
        response = await self._post(
            "/internal/call",
            {
                "server": server,
                "tool": tool,
                "arguments": arguments,
                "call_id": call_id,
                "run_id": run_id,
                "owner_id": owner_id,
            },
        )
        if response.status_code in NOT_RETRYABLE:
            reason = NOT_RETRYABLE[httpx.codes(response.status_code)]
            log.warning("gateway.unavailable", server=server, tool=tool, reason=reason)
            return ToolResult(
                tool_call_id=call_id, content=f"{tool} failed: {reason}", is_error=True
            )

        return ToolResult(**response.json())


class RoutedToolRegistry:
    """Sends each server to whichever registry owns it, defaulting to the local stdio one.

    Two implementations now exist for a real reason, not a speculative one: servers with no
    credentials stay cheap local subprocesses, and the ones holding a user's mailbox live behind
    the gateway. A harness names a server; where it runs is worker configuration, as before.
    """

    def __init__(self, default: ToolRegistry, routes: dict[str, ToolRegistry]) -> None:
        self.default = default
        self.routes = routes

    async def list_tools(
        self, servers: list[str], run_id: str = "", owner_id: str = ""
    ) -> dict[str, list[ToolSchema]]:
        out: dict[str, list[ToolSchema]] = {}
        by_registry: dict[int, tuple[ToolRegistry, list[str]]] = {}
        for name in servers:
            registry = self.routes.get(name, self.default)
            by_registry.setdefault(id(registry), (registry, []))[1].append(name)

        for registry, names in by_registry.values():
            out.update(await registry.list_tools(names, run_id, owner_id))
        return out

    async def call(
        self,
        server: str,
        tool: str,
        arguments: dict[str, Any],
        call_id: str,
        run_id: str = "",
        owner_id: str = "",
    ) -> ToolResult:
        registry = self.routes.get(server, self.default)
        return await registry.call(server, tool, arguments, call_id, run_id, owner_id)
