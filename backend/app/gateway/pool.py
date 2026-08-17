import asyncio
import contextlib
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import structlog
from mcp import ClientSession, StdioServerParameters

from app.core.config import settings
from app.domain.types import ToolResult, ToolSchema
from app.gateway.mailboxes import discard_mailbox_home, write_mailbox_home
from app.mcp.client import open_session, result_text

log = structlog.get_logger()

SWEEP_SECONDS = 30


class PoolFull(Exception):
    pass


# Its own function so a pool test can spawn something cheap and stateless instead of a real
# mailbox server. EMAIL_AGENT_MCP_HOME is the whole credential handoff: one directory per owner,
# holding one token file, and the server reads no credentials from anywhere else.
def server_params(home: Path) -> StdioServerParameters:
    return StdioServerParameters(
        command=str((settings.mcp_bin_dir / "email-agent-mcp").resolve()),
        args=["serve"],
        env={**os.environ, "EMAIL_AGENT_MCP_HOME": str(home)},
    )


@dataclass
class _Entry:
    key: tuple[str, str]
    session: ClientSession
    schemas: list[ToolSchema]
    task: asyncio.Task[None]
    stop: asyncio.Event
    home: Path
    last_used: float
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class SessionPool:
    """One MCP subprocess per (server, owner), spawned lazily and evicted when idle.

    Keyed by owner and not shared, which is the entire point: two runs belonging to different
    people must never meet on one session. Two runs belonging to the *same* person may, because
    the credential and the mailbox are identical — that is where the reuse comes from.
    """

    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], _Entry] = {}
        # Held only while spawning, so two concurrent first-calls for one owner produce one
        # subprocess rather than two.
        self.spawn_lock = asyncio.Lock()
        self.sweeper: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self.sweeper = asyncio.create_task(self._sweep_forever())

    async def stop(self) -> None:
        # Awaited, not just cancelled: the sweeper may be halfway through dropping a session, and
        # tearing the pool down underneath it leaves an orphaned subprocess nobody will reap.
        if self.sweeper:
            self.sweeper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.sweeper
            self.sweeper = None
        for key in list(self.entries):
            await self._drop(key)

    async def _spawn(self, server: str, owner_id: str, email: str, refresh_token: str) -> _Entry:
        home = write_mailbox_home(email, refresh_token)
        params = server_params(home)
        try:
            session, schemas, task, stop = await open_session(params, f"{server}:{owner_id}")
        except BaseException:
            discard_mailbox_home(home)
            raise

        entry = _Entry(
            key=(server, owner_id),
            session=session,
            schemas=schemas,
            task=task,
            stop=stop,
            home=home,
            last_used=time.monotonic(),
        )
        self.entries[(server, owner_id)] = entry
        log.info("gateway.session_opened", server=server, owner_id=owner_id, live=len(self.entries))
        return entry

    async def acquire(self, server: str, owner_id: str, email: str, refresh_token: str) -> _Entry:
        entry = self.entries.get((server, owner_id))
        if entry is not None:
            entry.last_used = time.monotonic()
            return entry

        async with self.spawn_lock:
            entry = self.entries.get((server, owner_id))
            if entry is not None:
                entry.last_used = time.monotonic()
                return entry
            if len(self.entries) >= settings.gateway_max_sessions:
                await self._evict_one()
            return await self._spawn(server, owner_id, email, refresh_token)

    async def _evict_one(self) -> None:
        idle = [(e.last_used, k) for k, e in self.entries.items() if not e.lock.locked()]
        if not idle:
            raise PoolFull("every session is busy")
        await self._drop(min(idle)[1])

    async def _drop(self, key: tuple[str, str]) -> None:
        entry = self.entries.pop(key, None)
        if entry is None:
            return
        entry.stop.set()
        try:
            await asyncio.wait_for(entry.task, timeout=10)
        except (TimeoutError, Exception):
            # CancelledError is deliberately *not* caught here. It means someone is shutting this
            # task down, and swallowing it leaves the sweeper looping forever while whoever
            # cancelled it waits for a task that will never end.
            entry.task.cancel()
        discard_mailbox_home(entry.home)
        log.info("gateway.session_closed", server=key[0], owner_id=key[1])

    async def _sweep_forever(self) -> None:
        while True:
            await asyncio.sleep(SWEEP_SECONDS)
            cutoff = time.monotonic() - settings.gateway_idle_seconds
            for key, entry in list(self.entries.items()):
                if entry.lock.locked() or entry.last_used > cutoff:
                    continue
                # Re-checked under the lock: a caller can take it between the probe above and the
                # acquire below, and evicting a session mid-call would kill a live tool call.
                async with entry.lock:
                    if entry.last_used <= cutoff:
                        await self._drop(key)

    async def call(
        self, entry: _Entry, tool: str, arguments: dict[str, Any], call_id: str
    ) -> ToolResult:
        # An entry is only ever removed while holding its lock, so a caller that was waiting for
        # that lock can end up holding a dead one. No second lock closes that: a dead pipe raises,
        # the worker retries the activity, and the next attempt spawns a fresh subprocess.
        async with entry.lock:
            entry.last_used = time.monotonic()
            try:
                result = await entry.session.call_tool(tool, arguments)
            except Exception:
                # The subprocess died or the pipe broke. Drop it so the next attempt respawns, and
                # let it escape as a 5xx: infrastructure failure, which Temporal should retry.
                log.warning("gateway.session_failed", server=entry.key[0], tool=tool)
                self.entries.pop(entry.key, None)
                entry.stop.set()
                discard_mailbox_home(entry.home)
                raise
        return result_text(result, call_id)
