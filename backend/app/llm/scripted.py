from dataclasses import dataclass, field
from typing import Any

from app.domain.types import Message, ModelResponse

# The test double that makes replay provable. A real model is non-deterministic, slow, and
# costs money, so a resumed run producing different text tells you nothing about whether replay
# worked. This returns a fixed sequence and records every call, which is what lets a test assert
# "after resuming, the model was called 3 times in total, not 5".
#
# The call log lives on the instance, so a durability test keeps one ScriptedModel and hands it
# to both the original worker and its replacement.


@dataclass
class RecordedCall:
    messages: list[Message]
    tools: list[dict[str, Any]]
    model: str | None


class ScriptExhausted(RuntimeError):
    pass


@dataclass
class ScriptedModel:
    # An Exception in the script is raised instead of returned, which is how a test exercises
    # activity retries without needing a real failure.
    script: list[ModelResponse | Exception] = field(default_factory=list)
    calls: list[RecordedCall] = field(default_factory=list)

    @property
    def call_count(self) -> int:
        return len(self.calls)

    async def complete(
        self, messages: list[Message], tools: list[dict[str, Any]], model: str | None = None
    ) -> ModelResponse:
        self.calls.append(RecordedCall(messages=list(messages), tools=list(tools), model=model))
        if len(self.calls) > len(self.script):
            raise ScriptExhausted(
                f"model called {len(self.calls)} times, script has {len(self.script)} entries"
            )
        entry = self.script[len(self.calls) - 1]
        if isinstance(entry, Exception):
            raise entry
        return entry
