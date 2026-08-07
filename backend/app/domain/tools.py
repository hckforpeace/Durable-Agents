from typing import Any

from app.domain.types import ToolSchema

# MCP namespaces tools per server, but a model sees one flat list, so names are qualified as
# "server__tool". Double underscore because the OpenAI-compatible APIs restrict tool names to
# [a-zA-Z0-9_-] and MCP server names may contain hyphens, which would make a single separator
# ambiguous.
SEPARATOR = "__"


def qualify(server: str, tool: str) -> str:
    return f"{server}{SEPARATOR}{tool}"


def split_qualified(name: str) -> tuple[str, str]:
    server, _, tool = name.partition(SEPARATOR)
    if not tool:
        raise ValueError(f"not a qualified tool name: {name!r}")
    return server, tool


def to_model_format(server: str, schemas: list[ToolSchema]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": qualify(server, s.name),
                "description": s.description,
                # An MCP server may omit inputSchema properties for a no-argument tool, but the
                # model APIs reject a function with no parameters object.
                "parameters": s.input_schema or {"type": "object", "properties": {}},
            },
        }
        for s in schemas
    ]


def select_tools(
    available: dict[str, list[ToolSchema]], allowed_servers: list[str]
) -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = []
    for server in allowed_servers:
        if server not in available:
            raise ValueError(f"harness step requires unknown tool server: {server!r}")
        tools.extend(to_model_format(server, available[server]))
    return tools
