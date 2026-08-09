from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

# Everything here crosses the Temporal boundary: workflow arguments, activity arguments and
# activity results are all serialised into the event history. Plain dataclasses, no behaviour
# beyond what is needed to build a transcript, and nothing that reaches for I/O.
#
# Temporal's converter rebuilds these from type hints, so a StrEnum survives the round trip and
# is still a str for the model API. The values are part of the wire format: renaming one breaks
# any run resumed from an older event history.


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass
class ToolSchema:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    # Opaque provider state that has to come back verbatim on the next request. Gemini 3 signs each
    # tool call with a thought_signature and rejects the follow-up turn if it is missing. The domain
    # never reads this — it only has to survive the transcript and the activity boundary.
    provider_meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Message:
    role: Role
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None


@dataclass
class ModelResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def is_final(self) -> bool:
        return not self.tool_calls


@dataclass
class ToolResult:
    tool_call_id: str
    content: str
    is_error: bool = False


@dataclass
class StepSpec:
    position: int
    instructions: str
    tool_servers: list[str] = field(default_factory=list)
    max_turns: int = 10


@dataclass
class HarnessSpec:
    name: str
    steps: list[StepSpec]
    model: str | None = None
    description: str = ""


@dataclass
class StepOutcome:
    position: int
    summary: str
    turns_used: int
    hit_turn_limit: bool = False
