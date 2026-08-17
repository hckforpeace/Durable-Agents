import uuid

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.db import get_session
from app.db.models import ConnectionStatus, RunStatus
from app.gateway import main as gw
from app.mcp.gateway import GatewayToolRegistry
from tests.conftest import OWNER
from tests.integration.test_gateway_api import TOKEN, FakePool, connect, make_run

pytestmark = pytest.mark.integration

# The client is driven against the real gateway app rather than a stub, because the failure this
# guards against is the two halves disagreeing on the wire — a renamed field or a status code that
# means something else on the other side. Only the subprocess pool and Google are faked.


@pytest.fixture
async def registry(sessions, monkeypatch):
    fake = FakePool()
    monkeypatch.setattr(gw, "pool", fake)
    monkeypatch.setattr(gw.settings, "gateway_service_token", TOKEN)

    async def no_refresh(session, connection):
        return "ya29.access"

    monkeypatch.setattr(gw, "refresh_access_token", no_refresh)
    monkeypatch.setattr(gw, "decrypt", lambda value: "1//refresh")

    async def override():
        async with sessions() as session:
            yield session

    gw.app.dependency_overrides[get_session] = override
    registry = GatewayToolRegistry(base_url="http://gateway", token=TOKEN)
    registry.client = AsyncClient(
        transport=ASGITransport(app=gw.app),
        base_url="http://gateway",
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    registry.pool = fake
    yield registry
    await registry.stop()
    gw.app.dependency_overrides.clear()


async def test_a_tool_call_round_trips_through_the_gateway(registry, sessions):
    await connect(sessions)
    run = await make_run(sessions)

    result = await registry.call(
        "gmail", "search_emails", {"query": "invoice"}, "c1", str(run.id), str(OWNER)
    )

    assert result.tool_call_id == "c1"
    assert result.content == "ran search_emails"
    assert not result.is_error
    assert registry.pool.calls == [("search_emails", {"query": "invoice"})]


async def test_only_read_tools_come_back_from_list_tools(registry, sessions):
    await connect(sessions)
    run = await make_run(sessions)

    tools = await registry.list_tools(["gmail"], str(run.id), str(OWNER))

    assert [schema.name for schema in tools["gmail"]] == ["search_emails"]


async def test_a_missing_connection_becomes_a_tool_error_not_a_failure(registry, sessions):
    run = await make_run(sessions)

    result = await registry.call("gmail", "search_emails", {}, "c1", str(run.id), str(OWNER))

    assert result.is_error
    assert "no mailbox is connected" in result.content


async def test_a_broken_connection_becomes_a_tool_error(registry, sessions):
    await connect(sessions, status=ConnectionStatus.BROKEN)
    run = await make_run(sessions)

    result = await registry.call("gmail", "search_emails", {}, "c1", str(run.id), str(OWNER))

    assert result.is_error
    assert "needs reconnecting" in result.content


async def test_a_disconnected_mailbox_advertises_no_tools(registry, sessions):
    run = await make_run(sessions)

    assert await registry.list_tools(["gmail"], str(run.id), str(OWNER)) == {"gmail": []}


async def test_a_run_that_finished_raises_so_temporal_retries(registry, sessions):
    # 403, deliberately not in the not-retryable map: a workflow calling tools after its run went
    # terminal is a bug in us, and it should surface as a failure rather than as a polite message
    # handed to the model.
    await connect(sessions)
    run = await make_run(sessions, status=RunStatus.COMPLETED)

    with pytest.raises(httpx.HTTPStatusError):
        await registry.call("gmail", "search_emails", {}, "c1", str(run.id), str(OWNER))


async def test_a_bad_service_token_raises(sessions, registry):
    await connect(sessions)
    run = await make_run(sessions)
    registry.client.headers["Authorization"] = "Bearer wrong"

    with pytest.raises(httpx.HTTPStatusError):
        await registry.call("gmail", "search_emails", {}, "c1", str(run.id), str(OWNER))


async def test_someone_elses_run_raises(registry, sessions):
    await connect(sessions)
    run = await make_run(sessions, owner=uuid.uuid4())

    with pytest.raises(httpx.HTTPStatusError):
        await registry.call("gmail", "search_emails", {}, "c1", str(run.id), str(OWNER))
