import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

import structlog
from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.usecases.connections import (
    ConnectionBroken,
    load_connection,
    refresh_access_token,
)
from app.core.config import settings
from app.core.crypto import decrypt
from app.core.db import get_session
from app.db.models import TERMINAL_RUN_STATUSES, ConnectionStatus, Run
from app.domain.types import ToolResult, ToolSchema
from app.gateway.mailboxes import READ_ONLY_TOOLS, sweep_stale_homes
from app.gateway.pool import PoolFull, SessionPool

log = structlog.get_logger()

pool = SessionPool()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    sweep_stale_homes()
    await pool.start()
    yield
    await pool.stop()


app = FastAPI(title="Durable Agents MCP Gateway", lifespan=lifespan)

Session = Annotated[AsyncSession, Depends(get_session)]


class ListToolsBody(BaseModel):
    servers: list[str]
    run_id: str
    owner_id: str


class CallBody(BaseModel):
    server: str
    tool: str
    arguments: dict[str, Any] = {}
    call_id: str
    run_id: str
    owner_id: str


def _authenticate(token: str | None) -> None:
    # Layer one: this caller is one of our workers. On its own it would be a key to every mailbox,
    # which is why it is not the only layer.
    if not settings.gateway_service_token:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "gateway token is not configured")
    if token != f"Bearer {settings.gateway_service_token}":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad service token")


async def _resolve_owner(session: AsyncSession, run_id: str, claimed_owner: str) -> uuid.UUID:
    """Derive the owner from the run itself. The body's owner_id is a claim, never an instruction.

    This is what makes a stolen or misused service token useless for reading somebody else's mail:
    the caller must name a live run, and it only gets the owner that run already belongs to. It
    also expires on its own — a run reaching a terminal state revokes the access it implied, with
    no TTL to tune and no refresh path, which a run-scoped token would have needed.
    """
    try:
        run = await session.get(Run, uuid.UUID(run_id))
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown run") from None
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown run")
    if run.status in TERMINAL_RUN_STATUSES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "run is finished")
    if str(run.owner_id) != claimed_owner:
        log.error("gateway.owner_mismatch", run_id=run_id, claimed=claimed_owner)
        raise HTTPException(status.HTTP_403_FORBIDDEN, "run does not belong to that owner")
    return run.owner_id


async def _acquire(session: AsyncSession, server: str, owner_id: uuid.UUID) -> Any:
    connection = await load_connection(session, owner_id)
    if connection is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_connected")
    if connection.status == ConnectionStatus.BROKEN:
        raise HTTPException(status.HTTP_409_CONFLICT, "connection_broken")

    # Preflight refresh. The BYOK file hands the server the *refresh* token and it manages access
    # tokens itself, so a dead grant would otherwise surface as an opaque tool error from a
    # subprocess we already paid to spawn — or worse, as the server's "demo mode", where every
    # tool returns a structured error that reads nothing like "reconnect your mailbox".
    try:
        await refresh_access_token(session, connection)
    except ConnectionBroken as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "connection_broken") from exc

    try:
        return await pool.acquire(
            server, str(owner_id), connection.email, decrypt(connection.refresh_token_enc)
        )
    except PoolFull as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


@app.get("/health")
async def health() -> dict[str, str | int]:
    return {"status": "ok", "sessions": len(pool.entries)}


@app.post("/internal/list-tools")
async def list_tools(
    body: ListToolsBody, session: Session, authorization: str | None = Header(default=None)
) -> dict[str, list[ToolSchema]]:
    _authenticate(authorization)
    owner_id = await _resolve_owner(session, body.run_id, body.owner_id)

    out: dict[str, list[ToolSchema]] = {}
    for server in body.servers:
        entry = await _acquire(session, server, owner_id)
        out[server] = [s for s in entry.schemas if s.name in READ_ONLY_TOOLS]
    return out


@app.post("/internal/call")
async def call(
    body: CallBody, session: Session, authorization: str | None = Header(default=None)
) -> ToolResult:
    _authenticate(authorization)
    owner_id = await _resolve_owner(session, body.run_id, body.owner_id)

    # Filtered here as well as in list-tools. The advertised list is a suggestion; a model is
    # perfectly capable of inventing a tool name it was never shown. Three independent barriers —
    # the list, this check, and gmail.readonly at Google's end — and only the last is beyond an
    # attacker's reach, so the first two exist to keep one bug from being a breach.
    if body.tool not in READ_ONLY_TOOLS:
        log.warning("gateway.tool_refused", tool=body.tool, owner_id=str(owner_id))
        return ToolResult(
            tool_call_id=body.call_id,
            content=f"{body.tool} is not available: this mailbox is read-only",
            is_error=True,
        )

    entry = await _acquire(session, body.server, owner_id)
    return await pool.call(entry, body.tool, body.arguments, body.call_id)
