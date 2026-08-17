from pathlib import Path

from app.mcp.client import ServerConfig

# Which MCP servers a worker runs is worker configuration, never harness data: a harness stores
# only server names, so credentials and the sandbox root stay out of the database and the UI.
#
# The npm-published servers are launched from an installed binary rather than through `npx`.
# stdout is the JSON-RPC transport, and npm writes its install summary ("added 41 packages",
# "found 0 vulnerabilities") there — arriving mid-session it is logged as a parse error and
# discarded, but arriving during the handshake it breaks `initialize`, which the eager connect at
# boot turns into a dead worker. Installing ahead of time also removes a cold `npx` start from the
# path. `mcp-servers/package.json` pins the versions; `make install` populates the bin directory.


# Served by the gateway, not by this process, so there is no command to configure here — only the
# name a harness selects. The worker routes it away from its own stdio registry.
GATEWAY_SERVERS = ("gmail",)


def default_servers(sandbox_root: Path, bin_dir: Path) -> dict[str, ServerConfig]:
    root = sandbox_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    return {
        "filesystem": ServerConfig(
            command=str(bin_dir.resolve() / "mcp-server-filesystem"),
            args=[str(root)],
        ),
        # mcp-server-fetch has not been updated for MCP SDK 2.x and dies importing the renamed
        # McpError. It runs in its own uvx environment, so pinning its SDK is invisible to ours.
        "fetch": ServerConfig(command="uvx", args=["--with", "mcp<2", "mcp-server-fetch"]),
    }


def everything_server(bin_dir: Path) -> dict[str, ServerConfig]:
    return {"everything": ServerConfig(command=str(bin_dir.resolve() / "mcp-server-everything"))}
