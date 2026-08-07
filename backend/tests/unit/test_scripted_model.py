import pytest

from app.domain.types import Message, ModelResponse, Role, ToolCall
from app.llm.scripted import ScriptedModel, ScriptExhausted


async def test_returns_the_script_in_order():
    model = ScriptedModel(script=[ModelResponse(content="one"), ModelResponse(content="two")])
    assert (await model.complete([], [])).content == "one"
    assert (await model.complete([], [])).content == "two"


async def test_same_input_twice_gives_the_scripted_answer_not_a_repeat():
    # The point of the double: identical inputs must be distinguishable by call index, so a test
    # can tell "replayed from history" apart from "the model happened to say the same thing".
    model = ScriptedModel(script=[ModelResponse(content="first"), ModelResponse(content="second")])
    messages = [Message(role=Role.SYSTEM, content="same")]
    assert (await model.complete(messages, [])).content == "first"
    assert (await model.complete(messages, [])).content == "second"


async def test_records_every_call():
    model = ScriptedModel(script=[ModelResponse(), ModelResponse()])
    await model.complete([Message(role=Role.SYSTEM, content="a")], [{"name": "t"}], model="m")
    await model.complete([Message(role=Role.USER, content="b")], [])

    assert model.call_count == 2
    assert model.calls[0].messages[0].content == "a"
    assert model.calls[0].tools == [{"name": "t"}]
    assert model.calls[0].model == "m"
    assert model.calls[1].messages[0].role is Role.USER


async def test_recorded_messages_are_snapshots():
    # The workflow mutates its transcript between turns; the log must not mutate with it.
    model = ScriptedModel(script=[ModelResponse()])
    messages = [Message(role=Role.SYSTEM, content="a")]
    await model.complete(messages, [])
    messages.append(Message(role=Role.USER, content="added later"))
    assert len(model.calls[0].messages) == 1


async def test_running_past_the_script_is_an_error():
    model = ScriptedModel(script=[ModelResponse()])
    await model.complete([], [])
    with pytest.raises(ScriptExhausted):
        await model.complete([], [])


async def test_an_exception_in_the_script_is_raised():
    model = ScriptedModel(script=[RuntimeError("upstream down"), ModelResponse(content="ok")])
    with pytest.raises(RuntimeError, match="upstream down"):
        await model.complete([], [])
    assert (await model.complete([], [])).content == "ok"
    assert model.call_count == 2


async def test_tool_calls_come_back_intact():
    call = ToolCall(id="c1", name="fetch__fetch", arguments={"url": "https://example.com"})
    model = ScriptedModel(script=[ModelResponse(tool_calls=[call])])
    response = await model.complete([], [])
    assert not response.is_final
    assert response.tool_calls == [call]
