import uuid
from dataclasses import dataclass, field
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.db import get_session
from app.db.models import ConnectionStatus, OAuthConnection, Run, RunStatus
from app.domain.types import ToolResult, ToolSchema
from app.gateway import main as gw
from tests.conftest import OWNER

pytestmark = pytest.mark.integration

# Real Postgres, because the whole point of these routes is what they read out of the runs and
# oauth_connections tables. The subprocess pool and Google are faked: nothing here spawns Node or
# touches the network.

TOKEN = "test-service-token"
AUTH = {"authorization": f"Bearer {TOKEN}"}

SEARCH = ToolSchema(name="search_emails", description="search", input_schema={})
SEND = ToolSchema(name="send_email", description="send", input_schema={})


@dataclass
class FakePool:
    entries: dict[Any, Any] = field(default_factory=dict)
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    acquired: list[tuple[str, str, str]] = field(default_factory=list)

    async def acquire(self, server: str, owner_id: str, email: str, refresh_token: str) -> Any:
        self.acquired.append((server, owner_id, email))
        return type("Entry", (), {"schemas": [SEARCH, SEND]})()

    async def call(self, entry: Any, tool: str, arguments: dict[str, Any], call_id: str):
        self.calls.append((tool, arguments))
        return ToolResult(tool_call_id=call_id, content=f"ran {tool}")


@pytest.fixture
async def pool(monkeypatch):
    fake = FakePool()
    monkeypatch.setattr(gw, "pool", fake)
    monkeypatch.setattr(gw.settings, "gateway_service_token", TOKEN)

    async def no_refresh(session, connection):
        return "ya29.access"

    monkeypatch.setattr(gw, "refresh_access_token", no_refresh)
    monkeypatch.setattr(gw, "decrypt", lambda value: "1//refresh")
    return fake


@pytest.fixture
async def gateway(sessions, pool):
    async def override():
        async with sessions() as session:
            yield session

    gw.app.dependency_overrides[get_session] = override
    transport = ASGITransport(app=gw.app)
    async with AsyncClient(transport=transport, base_url="http://gateway") as http:
        yield http
    gw.app.dependency_overrides.clear()


async def make_run(sessions, owner: uuid.UUID = OWNER, status: RunStatus = RunStatus.RUNNING):
    run = Run(
        owner_id=owner,
        harness_snapshot={"name": "t", "steps": []},
        workflow_id=f"wf-{uuid.uuid4()}",
        status=status,
    )
    async with sessions() as session, session.begin():
        session.add(run)
    return run


async def connect(sessions, owner: uuid.UUID = OWNER, status=ConnectionStatus.CONNECTED):
    async with sessions() as session, session.begin():
        session.add(
            OAuthConnection(
                owner_id=owner,
                provider="gmail",
                email="pierre@example.com",
                refresh_token_enc="opaque",
                status=status,
            )
        )


def body(run: Run, owner: uuid.UUID = OWNER, tool: str = "search_emails") -> dict[str, Any]:
    return {
        "server": "gmail",
        "tool": tool,
        "arguments": {"query": "invoice"},
        "call_id": "c1",
        "run_id": str(run.id),
        "owner_id": str(owner),
    }


async def test_a_call_without_the_service_token_is_refused(gateway, sessions):
    run = await make_run(sessions)
    assert (await gateway.post("/internal/call", json=body(run))).status_code == 401
    bad = {"authorization": "Bearer wrong"}
    assert (await gateway.post("/internal/call", json=body(run), headers=bad)).status_code == 401


async def test_an_unknown_run_is_not_found(gateway, sessions):
    await connect(sessions)
    payload = {
        "server": "gmail",
        "tool": "search_emails",
        "arguments": {},
        "call_id": "c1",
        "run_id": str(uuid.uuid4()),
        "owner_id": str(OWNER),
    }
    assert (await gateway.post("/internal/call", json=payload, headers=AUTH)).status_code == 404


async def test_a_finished_run_no_longer_grants_access(gateway, sessions):
    await connect(sessions)
    run = await make_run(sessions, status=RunStatus.COMPLETED)
    response = await gateway.post("/internal/call", json=body(run), headers=AUTH)
    assert response.status_code == 403


async def test_a_run_belonging_to_someone_else_is_refused(gateway, sessions, pool):
    # The attack this closes: a worker holding the service token asking for a mailbox by naming
    # somebody else's owner id. The run row is the authority, not the request.
    await connect(sessions)
    run = await make_run(sessions, owner=uuid.uuid4())
    response = await gateway.post("/internal/call", json=body(run), headers=AUTH)
    assert response.status_code == 403
    assert pool.acquired == []


async def test_an_owner_who_never_connected_gets_not_connected(gateway, sessions):
    run = await make_run(sessions)
    response = await gateway.post("/internal/call", json=body(run), headers=AUTH)
    assert response.status_code == 404
    assert response.json()["detail"] == "not_connected"


async def test_a_broken_connection_reports_itself_as_broken(gateway, sessions):
    await connect(sessions, status=ConnectionStatus.BROKEN)
    run = await make_run(sessions)
    response = await gateway.post("/internal/call", json=body(run), headers=AUTH)
    assert response.status_code == 409
    assert response.json()["detail"] == "connection_broken"


async def test_a_write_tool_is_refused_as_a_tool_error_not_a_failure(gateway, sessions, pool):
    await connect(sessions)
    run = await make_run(sessions)
    response = await gateway.post("/internal/call", json=body(run, tool="send_email"), headers=AUTH)

    # 200 with is_error: the model invented a tool it was never offered, which is the model's
    # mistake to learn from, not an infrastructure failure to retry.
    assert response.status_code == 200
    assert response.json()["is_error"] is True
    assert pool.calls == []


async def test_a_read_tool_reaches_the_session(gateway, sessions, pool):
    await connect(sessions)
    run = await make_run(sessions)
    response = await gateway.post("/internal/call", json=body(run), headers=AUTH)

    assert response.status_code == 200
    assert response.json()["content"] == "ran search_emails"
    assert pool.calls == [("search_emails", {"query": "invoice"})]
    assert pool.acquired == [("gmail", str(OWNER), "pierre@example.com")]


async def test_only_read_tools_are_advertised(gateway, sessions):
    await connect(sessions)
    run = await make_run(sessions)
    response = await gateway.post(
        "/internal/list-tools",
        json={"servers": ["gmail"], "run_id": str(run.id), "owner_id": str(OWNER)},
        headers=AUTH,
    )

    assert response.status_code == 200
    assert [t["name"] for t in response.json()["gmail"]] == ["search_emails"]


async def test_two_owners_get_two_sessions(gateway, sessions, pool):
    other = uuid.uuid4()
    await connect(sessions)
    await connect(sessions, owner=other)
    mine, theirs = await make_run(sessions), await make_run(sessions, owner=other)

    await gateway.post("/internal/call", json=body(mine), headers=AUTH)
    await gateway.post("/internal/call", json=body(theirs, owner=other), headers=AUTH)

    assert [owner for _, owner, _ in pool.acquired] == [str(OWNER), str(other)]
