import asyncio
from dataclasses import dataclass, field
from typing import Any

import structlog
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.domain.types import ToolResult, ToolSchema

log = structlog.get_logger()


@dataclass
class ServerConfig:
    command: str
    args: list[str] = field(default_factory=list)
    env: dict[str, str] | None = None


@dataclass
class _Session:
    session: ClientSession
    schemas: list[ToolSchema]
    task: asyncio.Task[None]
    stop: asyncio.Event
    # One stdio pair per server, shared by every concurrent run on this worker. MCP multiplexes
    # by request id, but the SDK session is not documented as concurrency-safe, so calls to a
    # given server are serialised.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


async def open_session(
    params: StdioServerParameters, label: str
) -> tuple[ClientSession, list[ToolSchema], asyncio.Task[None], asyncio.Event]:
    """Spawn an MCP server and return its live session, its schemas, and the handles to stop it.

    The supervisor task is not decoration: `stdio_client` uses anyio cancel scopes, which must be
    entered and exited in the *same* task. Opening the connection in one function and closing it
    in another raises "attempted to exit cancel scope in a different task". So one task opens the
    connection, publishes the session, and then parks on `stop` until told to shut down. Using the
    session from other tasks is fine; only the enter and the exit are pinned.

    The caller owns the returned task and event: set the event, then await the task.
    """
    loop = asyncio.get_running_loop()
    ready: asyncio.Future[tuple[ClientSession, list[ToolSchema]]] = loop.create_future()
    stop = asyncio.Event()

    async def supervise() -> None:
        try:
            async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                schemas = [
                    ToolSchema(
                        name=t.name,
                        description=t.description or "",
                        input_schema=t.input_schema or {},
                    )
                    for t in listed.tools
                ]
                log.info("mcp.connected", server=label, tools=[s.name for s in schemas])
                ready.set_result((session, schemas))
                await stop.wait()
        except BaseException as exc:
            if not ready.done():
                ready.set_exception(exc)
            elif not isinstance(exc, asyncio.CancelledError):
                log.warning("mcp.server_exited", server=label, error=str(exc))

    task = asyncio.create_task(supervise())
    try:
        session, schemas = await ready
    except BaseException:
        task.cancel()
        raise
    return session, schemas, task, stop


def result_text(result: Any, call_id: str) -> ToolResult:
    text = "\n".join(
        c.text if hasattr(c, "text") else f"[{type(c).__name__}]" for c in result.content
    )
    return ToolResult(tool_call_id=call_id, content=text, is_error=bool(result.is_error))


class McpToolRegistry:
    """MCP servers as stdio subprocesses, spawned once and owned by the worker.

    Sessions are opened eagerly, because a cold `npx` start costs hundreds of milliseconds and is
    better paid at boot than mid-run. They die with the worker, which is the known limit: a run
    resumed on another worker gets fresh sessions, safe only because these servers are stateless
    per call.
    """

    def __init__(self, servers: dict[str, ServerConfig]) -> None:
        self.configs = servers
        self.sessions: dict[str, _Session] = {}

    async def start(self) -> None:
        for name in self.configs:
            await self._connect(name)

    async def stop(self) -> None:
        for name in list(self.sessions):
            await self._drop(name)

    async def _connect(self, name: str) -> _Session:
        if name not in self.configs:
            raise ValueError(f"no mcp server configured named {name!r}")

        config = self.configs[name]
        session, schemas, task, stop = await open_session(
            StdioServerParameters(command=config.command, args=config.args, env=config.env), name
        )
        entry = _Session(session=session, schemas=schemas, task=task, stop=stop)
        self.sessions[name] = entry
        return entry

    async def _drop(self, name: str) -> None:
        entry = self.sessions.pop(name, None)
        if entry is None:
            return
        entry.stop.set()
        try:
            await asyncio.wait_for(entry.task, timeout=10)
        except (TimeoutError, asyncio.CancelledError, Exception):
            entry.task.cancel()

    # owner_id and run_id are accepted and ignored: these servers are worker configuration, shared
    # by every user, and holding one session per owner here would multiply subprocesses for nothing.
    async def list_tools(
        self, servers: list[str], run_id: str = "", owner_id: str = ""
    ) -> dict[str, list[ToolSchema]]:
        out: dict[str, list[ToolSchema]] = {}
        for name in servers:
            entry = self.sessions.get(name) or await self._connect(name)
            out[name] = entry.schemas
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
        entry = self.sessions.get(server) or await self._connect(server)
        try:
            async with entry.lock:
                result = await entry.session.call_tool(tool, arguments)
        except Exception:
            # The subprocess died or the pipe broke. Drop the session so the next attempt
            # respawns it, and let the exception escape: this is infrastructure failure, not a
            # tool refusing, so Temporal should retry the activity rather than hand the model an
            # error it cannot act on.
            log.warning("mcp.session_failed", server=server, tool=tool)
            await self._drop(server)
            raise

        return result_text(result, call_id)
