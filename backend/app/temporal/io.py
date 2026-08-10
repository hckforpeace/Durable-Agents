from dataclasses import dataclass, field
from typing import Any

from app.domain.types import HarnessSpec, Message, StepOutcome, ToolCall

# Activity arguments and results. Kept in their own module with no heavy imports, so the workflow
# can import them without dragging the openai or mcp clients into Temporal's workflow sandbox.


@dataclass
class CallModelInput:
    messages: list[Message]
    tools: list[dict[str, Any]] = field(default_factory=list)
    model: str | None = None


@dataclass
class CallToolInput:
    call: ToolCall
    run_id: str = ""
    idempotency_key: str = ""


@dataclass
class RecordEventInput:
    run_id: str
    seq: int
    kind: str
    step_position: int | None = None
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class RunInput:
    run_id: str
    spec: HarnessSpec
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class RunOutcome:
    steps: list[StepOutcome]
    final_summary: str
