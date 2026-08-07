from app.domain.transcript import Transcript
from app.domain.truncation import (
    DROPPED_MARKER,
    carry_over_for_next_step,
    truncate_transcript,
)
from app.domain.types import Message, ModelResponse, Role, ToolResult


def test_carry_over_is_the_last_assistant_message():
    t = Transcript.for_step("Do it.")
    t.add_response(ModelResponse(content="first"))
    t.add_tool_result(ToolResult(tool_call_id="c1", content="tool noise"))
    t.add_response(ModelResponse(content="final answer"))
    assert carry_over_for_next_step(t) == "final answer"


def test_carry_over_skips_empty_tool_call_turns():
    t = Transcript.for_step("Do it.")
    t.add_response(ModelResponse(content="something useful"))
    t.add_response(ModelResponse(content="   "))
    assert carry_over_for_next_step(t) == "something useful"


def test_carry_over_is_empty_when_the_model_never_spoke():
    assert carry_over_for_next_step(Transcript.for_step("Do it.")) == ""


def test_carry_over_is_capped():
    t = Transcript.for_step("Do it.")
    t.add_response(ModelResponse(content="x" * 100))
    out = carry_over_for_next_step(t, limit=10)
    assert out == "x" * 10 + "\n[truncated]"


def test_short_transcripts_are_untouched():
    t = Transcript.for_step("Do it.")
    t.add_response(ModelResponse(content="hello"))
    out, dropped = truncate_transcript(t, limit=1000)
    assert dropped == 0
    assert out is t


def test_oldest_tool_results_are_dropped_first():
    t = Transcript.for_step("Do it.")
    for i in range(3):
        t.add_tool_result(ToolResult(tool_call_id=f"c{i}", content="y" * 1000))

    out, dropped = truncate_transcript(t, limit=1200)

    assert dropped == 2
    assert out.messages[1].content == DROPPED_MARKER
    assert out.messages[2].content == DROPPED_MARKER
    assert out.messages[3].content == "y" * 1000


def test_stops_dropping_once_under_the_limit():
    t = Transcript.for_step("Do it.")
    for i in range(5):
        t.add_tool_result(ToolResult(tool_call_id=f"c{i}", content="y" * 1000))

    out, dropped = truncate_transcript(t, limit=3000)

    assert dropped == 3
    assert sum(len(m.content) for m in out.messages) <= 3000
    assert out.messages[-1].content == "y" * 1000


def test_dropped_tool_results_keep_their_tool_call_id():
    # A tool message without its id is rejected by the model APIs, so the message must stay.
    t = Transcript(messages=[Message(role=Role.TOOL, content="z" * 500, tool_call_id="c1")])
    out, _ = truncate_transcript(t, limit=10)
    assert out.messages[0].tool_call_id == "c1"
    assert out.messages[0].role is Role.TOOL


def test_assistant_and_system_messages_are_never_dropped():
    t = Transcript.for_step("s" * 500)
    t.add_response(ModelResponse(content="a" * 500))
    out, dropped = truncate_transcript(t, limit=10)
    assert dropped == 0
    assert [m.content for m in out.messages] == ["s" * 500, "a" * 500]
