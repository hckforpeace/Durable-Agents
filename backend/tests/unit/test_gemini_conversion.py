from app.domain.types import Message, Role, ToolCall
from app.llm.gemini import parse_completion, to_openai_messages


def completion(message: dict, usage: dict | None = None) -> dict:
    return {"choices": [{"message": message}], "usage": usage}


def test_plain_roles_pass_through_as_strings():
    out = to_openai_messages(
        [Message(role=Role.SYSTEM, content="sys"), Message(role=Role.USER, content="hi")]
    )
    assert out == [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "hi"},
    ]


def test_a_system_only_transcript_gains_a_user_turn():
    # Gemini folds system into systemInstruction, so a step opening with nothing but its
    # instructions would send empty contents and be rejected.
    out = to_openai_messages([Message(role=Role.SYSTEM, content="Do the thing.")])
    assert out == [
        {"role": "system", "content": "Do the thing."},
        {"role": "user", "content": "Begin."},
    ]


def test_tool_results_carry_their_call_id():
    out = to_openai_messages([Message(role=Role.TOOL, content="ok", tool_call_id="c1")])
    assert out == [{"role": "tool", "tool_call_id": "c1", "content": "ok"}]


def test_assistant_tool_calls_are_serialised_with_json_arguments():
    call = ToolCall(id="c1", name="fs__write", arguments={"path": "a.md"})
    [out] = to_openai_messages([Message(role=Role.ASSISTANT, tool_calls=[call])])

    assert out["role"] == "assistant"
    # Never null: some providers reject a null content next to tool_calls.
    assert out["content"] == ""
    assert out["tool_calls"][0]["function"]["arguments"] == '{"path": "a.md"}'
    assert out["tool_calls"][0]["type"] == "function"


def test_provider_meta_is_captured_and_replayed_verbatim():
    # Gemini 3 signs every tool call and rejects the follow-up turn if the signature is not echoed
    # back, so this round trip is what makes multi-turn tool use work at all.
    signed = {"google": {"thought_signature": "abc123"}}
    response = parse_completion(
        completion(
            {
                "content": None,
                "tool_calls": [
                    {
                        "id": "c1",
                        "function": {"name": "now", "arguments": "{}"},
                        "extra_content": signed,
                    }
                ],
            }
        )
    )
    assert response.tool_calls[0].provider_meta == signed

    [out] = to_openai_messages([Message(role=Role.ASSISTANT, tool_calls=response.tool_calls)])
    assert out["tool_calls"][0]["extra_content"] == signed


def test_absent_provider_meta_is_omitted_rather_than_sent_empty():
    call = ToolCall(id="c1", name="fs__write", arguments={})
    [out] = to_openai_messages([Message(role=Role.ASSISTANT, tool_calls=[call])])
    assert "extra_content" not in out["tool_calls"][0]


def test_a_text_answer_is_parsed_as_final():
    response = parse_completion(completion({"content": "all done", "tool_calls": None}))
    assert response.content == "all done"
    assert response.is_final


def test_tool_calls_are_parsed_with_decoded_arguments():
    response = parse_completion(
        completion(
            {
                "content": None,
                "tool_calls": [
                    {
                        "id": "c1",
                        "function": {"name": "fs__write", "arguments": '{"path": "a.md"}'},
                    }
                ],
            }
        )
    )
    assert not response.is_final
    assert response.tool_calls == [ToolCall(id="c1", name="fs__write", arguments={"path": "a.md"})]
    # Null content next to tool calls must become an empty string, not None.
    assert response.content == ""


def test_malformed_arguments_degrade_instead_of_raising():
    # The model sometimes emits truncated JSON. Failing here would kill the step; an empty object
    # lets the tool reject it so the model can correct itself.
    response = parse_completion(
        completion(
            {
                "content": None,
                "tool_calls": [
                    {"id": "c1", "function": {"name": "fs__write", "arguments": "{bad"}}
                ],
            }
        )
    )
    assert response.tool_calls[0].arguments == {}


def test_missing_arguments_become_an_empty_object():
    response = parse_completion(
        completion({"content": None, "tool_calls": [{"id": "c1", "function": {"name": "now"}}]})
    )
    assert response.tool_calls[0].arguments == {}


def test_token_usage_is_captured_when_present():
    response = parse_completion(
        completion({"content": "hi"}, usage={"prompt_tokens": 12, "completion_tokens": 3})
    )
    assert (response.input_tokens, response.output_tokens) == (12, 3)


def test_missing_usage_is_tolerated():
    response = parse_completion(completion({"content": "hi"}))
    assert (response.input_tokens, response.output_tokens) == (0, 0)


def test_a_full_conversation_round_trips_into_provider_format():
    call = ToolCall(id="c1", name="fs__write", arguments={"path": "a.md"})
    out = to_openai_messages(
        [
            Message(role=Role.SYSTEM, content="Write a file."),
            Message(role=Role.ASSISTANT, tool_calls=[call]),
            Message(role=Role.TOOL, content="ok", tool_call_id="c1"),
            Message(role=Role.ASSISTANT, content="done"),
        ]
    )
    assert [m["role"] for m in out] == ["system", "assistant", "tool", "assistant"]
    assert out[3] == {"role": "assistant", "content": "done"}
