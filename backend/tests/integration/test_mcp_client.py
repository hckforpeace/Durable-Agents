import pytest
from mcp.shared.exceptions import MCPError

from app.domain.tools import to_model_format
from app.mcp.client import McpToolRegistry, ServerConfig
from app.mcp.servers import default_servers, everything_server

pytestmark = pytest.mark.integration

# Runs against the real @modelcontextprotocol/server-everything, which exists to be exercised:
# it ships tools that deliberately fail, sleep and return non-text content.


@pytest.fixture
async def everything():
    registry = McpToolRegistry(everything_server())
    await registry.start()
    yield registry
    await registry.stop()


async def test_tools_are_discovered_with_usable_schemas(everything: McpToolRegistry):
    available = await everything.list_tools(["everything"])
    names = [t.name for t in available["everything"]]
    assert "echo" in names

    echo = next(t for t in available["everything"] if t.name == "echo")
    assert echo.description
    assert echo.input_schema["properties"]["message"]["type"] == "string"


async def test_discovered_schemas_convert_to_model_functions(everything: McpToolRegistry):
    available = await everything.list_tools(["everything"])
    functions = to_model_format("everything", available["everything"])

    echo = next(f for f in functions if f["function"]["name"] == "everything__echo")
    assert echo["type"] == "function"
    assert "message" in echo["function"]["parameters"]["properties"]
    # Every name the model sees must be a legal function name for the OpenAI-compatible APIs.
    for f in functions:
        assert all(c.isalnum() or c in "_-" for c in f["function"]["name"])


async def test_a_tool_call_returns_its_text(everything: McpToolRegistry):
    result = await everything.call("everything", "echo", {"message": "hello"}, "c1")
    assert result.tool_call_id == "c1"
    assert result.content == "Echo: hello"
    assert not result.is_error


async def test_bad_arguments_come_back_as_an_error_result_not_an_exception(
    everything: McpToolRegistry,
):
    # MCP reports tool-level failures in the payload. They must reach the model as text so it can
    # correct itself, rather than raising and killing the step.
    result = await everything.call("everything", "echo", {}, "c1")
    assert result.is_error
    assert "validation" in result.content.lower()


async def test_an_unknown_tool_is_also_an_error_result(everything: McpToolRegistry):
    result = await everything.call("everything", "no_such_tool", {}, "c1")
    assert result.is_error
    assert "not found" in result.content.lower()


async def test_an_unconfigured_server_raises(everything: McpToolRegistry):
    with pytest.raises(ValueError, match="no mcp server configured"):
        await everything.call("nope", "echo", {}, "c1")


async def test_sessions_are_reused_across_calls(everything: McpToolRegistry):
    before = everything.sessions["everything"].session
    await everything.call("everything", "echo", {"message": "one"}, "c1")
    await everything.call("everything", "echo", {"message": "two"}, "c2")
    assert everything.sessions["everything"].session is before


async def test_a_dead_server_is_dropped_and_respawned(everything: McpToolRegistry):
    original = everything.sessions["everything"]

    # Tear the connection down underneath the session, the way a crashed subprocess would.
    original.stop.set()
    await original.task

    # Raises rather than returning an error result: a dead session is infrastructure failure, so
    # Temporal must retry the activity instead of telling the model the tool said no.
    with pytest.raises(MCPError, match="Connection closed"):
        await everything.call("everything", "echo", {"message": "hi"}, "c1")
    assert "everything" not in everything.sessions

    result = await everything.call("everything", "echo", {"message": "back"}, "c2")
    assert result.content == "Echo: back"
    assert everything.sessions["everything"] is not original


async def test_the_filesystem_server_writes_inside_the_sandbox(tmp_path):
    registry = McpToolRegistry(default_servers(tmp_path))
    await registry.start()
    try:
        available = await registry.list_tools(["filesystem"])
        assert any(t.name == "write_file" for t in available["filesystem"])

        result = await registry.call(
            "filesystem",
            "write_file",
            {"path": str(tmp_path / "report.md"), "content": "# hello"},
            "c1",
        )
        assert not result.is_error, result.content
        assert (tmp_path / "report.md").read_text() == "# hello"
    finally:
        await registry.stop()


async def test_the_filesystem_server_refuses_to_escape_the_sandbox(tmp_path):
    # The sandbox root is a real boundary enforced by the server, not a convention we rely on
    # the model to respect.
    registry = McpToolRegistry(default_servers(tmp_path))
    await registry.start()
    try:
        result = await registry.call(
            "filesystem",
            "write_file",
            {"path": "/tmp/escaped.md", "content": "nope"},
            "c1",
        )
        assert result.is_error
    finally:
        await registry.stop()


async def test_the_fetch_server_starts_and_exposes_its_tool(tmp_path):
    # Guards the pinned `mcp<2` in servers.py: without it this server dies on import against
    # SDK 2.x, and the failure would otherwise only show up on the first real run.
    registry = McpToolRegistry(default_servers(tmp_path))
    await registry.start()
    try:
        available = await registry.list_tools(["fetch"])
        assert [t.name for t in available["fetch"]] == ["fetch"]
    finally:
        await registry.stop()


async def test_stopping_closes_every_session():
    registry = McpToolRegistry(
        {
            "everything": ServerConfig(
                command="npx", args=["-y", "@modelcontextprotocol/server-everything"]
            )
        }
    )
    await registry.start()
    assert registry.sessions
    await registry.stop()
    assert not registry.sessions
