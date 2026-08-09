import json
from typing import Any

import structlog
from openai import AsyncOpenAI

from app.core.config import settings
from app.domain.types import Message, ModelResponse, Role, ToolCall

log = structlog.get_logger()

# Targets Gemini's OpenAI-compatible endpoint rather than google-genai, so the same adapter also
# reaches DeepSeek, Qwen, Groq, a local Ollama, or Mistral by changing base_url and model.


def to_openai_messages(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        if m.role is Role.TOOL:
            out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
        elif m.role is Role.ASSISTANT and m.tool_calls:
            out.append(
                {
                    "role": "assistant",
                    # A null content alongside tool_calls is rejected by some providers, so an
                    # empty string is used instead.
                    "content": m.content or "",
                    "tool_calls": [
                        {
                            "id": c.id,
                            "type": "function",
                            "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
                            **({"extra_content": c.provider_meta} if c.provider_meta else {}),
                        }
                        for c in m.tool_calls
                    ],
                }
            )
        else:
            out.append({"role": str(m.role), "content": m.content})

    # A step with no carry-over opens with nothing but its system prompt. OpenAI accepts that;
    # Gemini folds system into systemInstruction and then rejects the request for empty contents.
    if all(m["role"] == "system" for m in out):
        out.append({"role": "user", "content": "Begin."})
    return out


def parse_completion(payload: dict[str, Any]) -> ModelResponse:
    choice = payload["choices"][0]["message"]
    usage = payload.get("usage") or {}

    calls: list[ToolCall] = []
    for raw in choice.get("tool_calls") or []:
        function = raw["function"]
        try:
            arguments = json.loads(function.get("arguments") or "{}")
        except json.JSONDecodeError:
            # A malformed argument blob must not kill the step. Passing an empty object lets the
            # tool reject it, and the model sees that error and can correct itself.
            log.warning("gemini.bad_tool_arguments", tool=function.get("name"))
            arguments = {}
        calls.append(
            ToolCall(
                id=raw["id"],
                name=function["name"],
                arguments=arguments,
                provider_meta=raw.get("extra_content") or {},
            )
        )

    return ModelResponse(
        content=choice.get("content") or "",
        tool_calls=calls,
        input_tokens=usage.get("prompt_tokens", 0),
        output_tokens=usage.get("completion_tokens", 0),
    )


class GeminiModel:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        max_retries: int = 4,
    ) -> None:
        key = api_key or settings.gemini_api_key
        if not key:
            raise ValueError("GEMINI_API_KEY is not set")
        self.default_model = model or settings.gemini_model
        # The SDK retries 429s and 5xxs with exponential backoff. Worth doing in-process: a rate
        # limit is transient and cheap to wait out, while letting it escape would burn one of the
        # activity's three Temporal attempts on something that needs a two-second pause.
        self.client = AsyncOpenAI(
            api_key=key,
            base_url=base_url or settings.gemini_base_url,
            max_retries=max_retries,
        )

    async def complete(
        self, messages: list[Message], tools: list[dict[str, Any]], model: str | None = None
    ) -> ModelResponse:
        completion = await self.client.chat.completions.create(
            model=model or self.default_model,
            messages=to_openai_messages(messages),  # type: ignore[arg-type]
            tools=tools or None,  # type: ignore[arg-type]
        )
        return parse_completion(completion.model_dump())
