import asyncio
import os
import uuid
from pathlib import Path

import pytest
from mcp import StdioServerParameters

from app.core.config import settings
from app.gateway import pool as pool_module
from app.gateway.pool import PoolFull, SessionPool

pytestmark = pytest.mark.integration

# Real subprocesses, but mcp-server-everything rather than the mail server: this is about the pool
# — one process per owner, isolated homes, eviction that does not kill a live call — and none of
# that needs a mailbox.


@pytest.fixture
def everything(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "gateway_mcp_home_root", tmp_path)

    def params(home: Path) -> StdioServerParameters:
        return StdioServerParameters(
            command=str((settings.mcp_bin_dir / "mcp-server-everything").resolve()),
            args=[],
            env={**os.environ, "EMAIL_AGENT_MCP_HOME": str(home)},
        )

    monkeypatch.setattr(pool_module, "server_params", params)


@pytest.fixture
async def pool(everything):
    p = SessionPool()
    yield p
    await p.stop()


async def test_two_owners_get_two_subprocesses_with_separate_homes(pool):
    alice, bob = str(uuid.uuid4()), str(uuid.uuid4())
    a = await pool.acquire("gmail", alice, "alice@example.com", "1//a")
    b = await pool.acquire("gmail", bob, "bob@example.com", "1//b")

    assert a is not b
    assert a.home != b.home
    assert len(pool.entries) == 2

    # The credential handoff, on disk: one token file per home, named for that owner's mailbox,
    # and readable by nobody else.
    assert [f.name for f in (a.home / "tokens").iterdir()] == ["alice-at-example-com.json"]
    assert [f.name for f in (b.home / "tokens").iterdir()] == ["bob-at-example-com.json"]
    assert oct((a.home / "tokens" / "alice-at-example-com.json").stat().st_mode)[-3:] == "600"
    assert oct(a.home.stat().st_mode)[-3:] == "700"


async def test_the_same_owner_reuses_one_subprocess(pool):
    alice = str(uuid.uuid4())
    first = await pool.acquire("gmail", alice, "alice@example.com", "1//a")
    second = await pool.acquire("gmail", alice, "alice@example.com", "1//a")

    assert first is second
    assert len(pool.entries) == 1


async def test_concurrent_first_calls_do_not_race_into_two_subprocesses(pool):
    alice = str(uuid.uuid4())
    entries = await asyncio.gather(
        *(pool.acquire("gmail", alice, "alice@example.com", "1//a") for _ in range(4))
    )
    assert len({id(e) for e in entries}) == 1
    assert len(pool.entries) == 1


async def test_dropping_a_session_takes_its_credentials_with_it(pool):
    alice = str(uuid.uuid4())
    entry = await pool.acquire("gmail", alice, "alice@example.com", "1//a")
    home = entry.home
    assert home.exists()

    await pool._drop(("gmail", alice))
    assert not home.exists()
    assert pool.entries == {}


async def test_eviction_never_takes_a_session_that_is_mid_call(pool, monkeypatch):
    monkeypatch.setattr(settings, "gateway_max_sessions", 1)
    alice, bob = str(uuid.uuid4()), str(uuid.uuid4())
    entry = await pool.acquire("gmail", alice, "alice@example.com", "1//a")

    async with entry.lock:
        # Alice's session is the only one and it is busy, so Bob cannot have a slot: better to
        # refuse than to kill a tool call that is already talking to a subprocess.
        with pytest.raises(PoolFull):
            await pool.acquire("gmail", bob, "bob@example.com", "1//b")

    # Once she is idle the same request evicts her and succeeds.
    await pool.acquire("gmail", bob, "bob@example.com", "1//b")
    assert list(pool.entries) == [("gmail", bob)]


async def test_an_idle_session_is_swept(pool, monkeypatch):
    monkeypatch.setattr(settings, "gateway_idle_seconds", 0)
    monkeypatch.setattr(pool_module, "SWEEP_SECONDS", 0.05)
    alice = str(uuid.uuid4())
    home = (await pool.acquire("gmail", alice, "alice@example.com", "1//a")).home

    await pool.start()
    # Waiting on the directory rather than on `entries`: the sweeper removes the entry first and
    # tears the subprocess down after, so an empty pool is not yet a reclaimed session.
    for _ in range(100):
        await asyncio.sleep(0.05)
        if not home.exists():
            break

    assert pool.entries == {}, "the sweeper never reclaimed an idle session"
    assert not home.exists(), "the session went but its credentials stayed on disk"


async def test_a_tool_call_goes_through_the_session(pool):
    alice = str(uuid.uuid4())
    entry = await pool.acquire("gmail", alice, "alice@example.com", "1//a")
    result = await pool.call(entry, "echo", {"message": "hello"}, "c1")

    assert result.tool_call_id == "c1"
    assert "hello" in result.content
    assert result.is_error is False
