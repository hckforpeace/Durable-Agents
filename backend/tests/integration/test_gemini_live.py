import pytest

from app.core.config import settings
from app.domain.types import Message, Role
from app.llm.gemini import GeminiModel

# Skipped without a key, so CI and offline work stay green. Run with a key set to confirm the
# provider still behaves the way the unit tests assume.
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not settings.gemini_api_key, reason="GEMINI_API_KEY not set"),
]

ECHO_TOOL = {
    "type": "function",
    "function": {
        "name": "everything__echo",
        "description": "Echoes back the input string",
        "parameters": {
            "type": "object",
            "properties": {"message": {"type": "string"}},
            "required": ["message"],
        },
    },
}


async def test_a_plain_question_comes_back_as_text():
    model = GeminiModel()
    response = await model.complete(
        [Message(role=Role.USER, content="Reply with exactly the word: pong")], []
    )
    assert response.is_final
    assert "pong" in response.content.lower()
    assert response.input_tokens > 0


async def test_the_model_asks_for_a_tool_when_one_fits():
    model = GeminiModel()
    response = await model.complete(
        [
            Message(role=Role.SYSTEM, content="Use the available tools to do what is asked."),
            Message(role=Role.USER, content="Echo the message 'hello there' using the tool."),
        ],
        [ECHO_TOOL],
    )
    assert not response.is_final
    call = response.tool_calls[0]
    assert call.name == "everything__echo"
    assert "hello there" in call.arguments["message"]


async def test_a_tool_result_can_be_fed_back_for_a_final_answer():
    # Exercises the whole message shape the workflow produces: an assistant turn carrying tool
    # calls, then a tool result, then a final answer. This is where provider quirks show up.
    model = GeminiModel()
    first = await model.complete(
        [
            Message(role=Role.SYSTEM, content="Use the available tools to do what is asked."),
            Message(role=Role.USER, content="Echo the message 'hello there' using the tool."),
        ],
        [ECHO_TOOL],
    )
    call = first.tool_calls[0]

    second = await model.complete(
        [
            Message(role=Role.SYSTEM, content="Use the available tools to do what is asked."),
            Message(role=Role.USER, content="Echo the message 'hello there' using the tool."),
            Message(role=Role.ASSISTANT, tool_calls=[call]),
            Message(role=Role.TOOL, content="Echo: hello there", tool_call_id=call.id),
        ],
        [ECHO_TOOL],
    )
    assert second.is_final
    assert "hello there" in second.content.lower()
