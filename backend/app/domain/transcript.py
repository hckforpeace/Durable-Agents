from dataclasses import dataclass, field

from app.domain.types import Message, ModelResponse, Role, ToolResult


@dataclass
class Transcript:
    messages: list[Message] = field(default_factory=list)

    @classmethod
    def for_step(cls, instructions: str, carry_over: str = "") -> "Transcript":
        messages = [Message(role=Role.SYSTEM, content=instructions)]
        if carry_over:
            messages.append(
                Message(role=Role.USER, content=f"Context from earlier steps:\n{carry_over}")
            )
        return cls(messages=messages)

    def add_response(self, response: ModelResponse) -> None:
        self.messages.append(
            Message(role=Role.ASSISTANT, content=response.content, tool_calls=response.tool_calls)
        )

    def add_tool_result(self, result: ToolResult) -> None:
        prefix = "ERROR: " if result.is_error else ""
        self.messages.append(
            Message(
                role=Role.TOOL,
                content=prefix + result.content,
                tool_call_id=result.tool_call_id,
            )
        )
