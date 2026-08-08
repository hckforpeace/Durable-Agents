from pathlib import Path

from app.mcp.client import ServerConfig

# Which MCP servers a worker runs is worker configuration, never harness data: a harness stores
# only server names, so credentials and the sandbox root stay out of the database and the UI.


def default_servers(sandbox_root: Path) -> dict[str, ServerConfig]:
    root = sandbox_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    return {
        "filesystem": ServerConfig(
            command="npx",
            args=["-y", "@modelcontextprotocol/server-filesystem", str(root)],
        ),
        # mcp-server-fetch has not been updated for MCP SDK 2.x and dies importing the renamed
        # McpError. It runs in its own uvx environment, so pinning its SDK is invisible to ours.
        "fetch": ServerConfig(command="uvx", args=["--with", "mcp<2", "mcp-server-fetch"]),
    }


def everything_server() -> dict[str, ServerConfig]:
    return {
        "everything": ServerConfig(
            command="npx", args=["-y", "@modelcontextprotocol/server-everything"]
        )
    }
