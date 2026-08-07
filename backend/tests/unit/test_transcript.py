from app.domain.transcript import Transcript
from app.domain.types import ModelResponse, ToolCall, ToolResult


def test_for_step_starts_with_instructions_only():
    t = Transcript.for_step("Fetch the pages.")
    assert [str(m.role) for m in t.messages] == ["system"]
    assert t.messages[0].content == "Fetch the pages."


def test_carry_over_is_a_separate_message():
    t = Transcript.for_step("Write the report.", carry_over="Found 3 sources.")
    assert [str(m.role) for m in t.messages] == ["system", "user"]
    assert "Found 3 sources." in t.messages[1].content


def test_tool_call_round_trip():
    t = Transcript.for_step("Do the thing.")
    call = ToolCall(id="c1", name="fetch", arguments={"url": "https://example.com"})
    t.add_response(ModelResponse(tool_calls=[call]))
    t.add_tool_result(ToolResult(tool_call_id="c1", content="page body"))

    assert [str(m.role) for m in t.messages] == ["system", "assistant", "tool"]
    assert t.messages[1].tool_calls == [call]
    assert t.messages[2].tool_call_id == "c1"
    assert t.messages[2].content == "page body"


def test_tool_errors_are_marked_for_the_model():
    t = Transcript.for_step("Do the thing.")
    t.add_tool_result(ToolResult(tool_call_id="c1", content="boom", is_error=True))
    assert t.messages[-1].content == "ERROR: boom"


def test_response_without_tool_calls_is_final():
    assert ModelResponse(content="done").is_final
    assert not ModelResponse(tool_calls=[ToolCall(id="c1", name="f", arguments={})]).is_final
