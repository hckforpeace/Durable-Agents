from typing import Any

from app.domain.types import ToolResult, ToolSchema
from app.mcp.gateway import RoutedToolRegistry


class Recorder:
    def __init__(self, label: str) -> None:
        self.label = label
        self.listed: list[list[str]] = []
        self.called: list[str] = []

    async def list_tools(
        self, servers: list[str], run_id: str = "", owner_id: str = ""
    ) -> dict[str, list[ToolSchema]]:
        self.listed.append(servers)
        return {
            name: [ToolSchema(name=f"{self.label}_tool", description="", input_schema={})]
            for name in servers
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
        self.called.append(server)
        return ToolResult(tool_call_id=call_id, content=self.label)


async def test_a_routed_server_goes_to_the_gateway_and_the_rest_stay_local():
    local, gateway = Recorder("local"), Recorder("gateway")
    tools = RoutedToolRegistry(local, {"gmail": gateway})

    assert (await tools.call("gmail", "search_emails", {}, "c1")).content == "gateway"
    assert (await tools.call("filesystem", "read_file", {}, "c2")).content == "local"
    assert local.called == ["filesystem"]
    assert gateway.called == ["gmail"]


async def test_listing_a_mixed_set_asks_each_registry_once_for_its_own_servers():
    local, gateway = Recorder("local"), Recorder("gateway")
    tools = RoutedToolRegistry(local, {"gmail": gateway})

    listed = await tools.list_tools(["filesystem", "gmail", "fetch"])

    assert set(listed) == {"filesystem", "gmail", "fetch"}
    assert listed["gmail"][0].name == "gateway_tool"
    assert listed["fetch"][0].name == "local_tool"
    # One call each, not one per server: the gateway spawns a subprocess per request and the local
    # registry has no reason to be asked twice.
    assert local.listed == [["filesystem", "fetch"]]
    assert gateway.listed == [["gmail"]]
