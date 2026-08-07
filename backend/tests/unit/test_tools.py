import pytest

from app.domain.tools import qualify, select_tools, split_qualified, to_model_format
from app.domain.types import ToolSchema

WRITE_FILE = ToolSchema(
    name="write_file",
    description="Write content to a file",
    input_schema={
        "type": "object",
        "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
        "required": ["path", "content"],
    },
)


def test_qualified_names_round_trip():
    assert qualify("filesystem", "write_file") == "filesystem__write_file"
    assert split_qualified("filesystem__write_file") == ("filesystem", "write_file")


def test_hyphenated_server_names_survive():
    name = qualify("my-server", "do_thing")
    assert split_qualified(name) == ("my-server", "do_thing")


def test_unqualified_name_is_rejected():
    with pytest.raises(ValueError):
        split_qualified("write_file")


def test_schema_becomes_a_model_function():
    [tool] = to_model_format("filesystem", [WRITE_FILE])
    assert tool["type"] == "function"
    assert tool["function"]["name"] == "filesystem__write_file"
    assert tool["function"]["description"] == "Write content to a file"
    assert tool["function"]["parameters"] == WRITE_FILE.input_schema


def test_missing_input_schema_becomes_an_empty_object():
    [tool] = to_model_format("time", [ToolSchema(name="now", description="", input_schema={})])
    assert tool["function"]["parameters"] == {"type": "object", "properties": {}}


def test_only_allowed_servers_are_offered():
    available = {
        "filesystem": [WRITE_FILE],
        "fetch": [ToolSchema(name="fetch", description="", input_schema={})],
    }
    tools = select_tools(available, ["fetch"])
    assert [t["function"]["name"] for t in tools] == ["fetch__fetch"]


def test_unknown_server_is_rejected_loudly():
    # A harness referencing a server the worker does not run must fail fast, not silently
    # hand the model a shorter tool list than the author asked for.
    with pytest.raises(ValueError, match="unknown tool server"):
        select_tools({"fetch": []}, ["filesystem"])
