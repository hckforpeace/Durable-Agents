from dataclasses import dataclass, field
from typing import Any

from app.domain.types import HarnessSpec, Message, StepOutcome, ToolCall, ToolSchema

# Activity arguments and results. Kept in their own module with no heavy imports, so the workflow
# can import them without dragging the openai or mcp clients into Temporal's workflow sandbox.


@dataclass
class CallModelInput:
    messages: list[Message]
    tools: list[dict[str, Any]] = field(default_factory=list)
    model: str | None = None


@dataclass
class ListToolsInput:
    servers: list[str]
    run_id: str = ""
    owner_id: str = ""


@dataclass
class CallToolInput:
    call: ToolCall
    run_id: str = ""
    idempotency_key: str = ""
    owner_id: str = ""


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
    # Whose run this is. Reaches the tool registry, which needs it to pick the right user's
    # credentials — see the continue-as-new hand-over below, where dropping it would be silent.
    owner_id: str = ""

    # Everything below is the hand-over for continue-as-new: the state a fresh execution needs to
    # carry on where the previous one stopped. All of it is bounded — a carry-over summary, not a
    # transcript — which is why the boundary is between steps and never mid-step.
    start_at: int = 0
    seq: int = 0
    paused: bool = False
    carry_over: str = ""
    completed: list[StepOutcome] = field(default_factory=list)
    tool_schemas: dict[str, list[ToolSchema]] | None = None
    # Tests force the boundary with a small number here; in production it stays None and Temporal's
    # own suggestion decides. Generating a real 10k-event history in a test is not worth it.
    max_history_events: int | None = None


@dataclass
class RunOutcome:
    steps: list[StepOutcome]
    final_summary: str
