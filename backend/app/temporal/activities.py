import uuid
from dataclasses import dataclass

from temporalio import activity

from app.db.base import EventSink
from app.domain.tools import split_qualified
from app.domain.types import ModelResponse, ToolResult, ToolSchema
from app.llm.base import Model
from app.mcp.base import ToolRegistry
from app.temporal.io import CallModelInput, CallToolInput, RecordEventInput

# Activities are methods rather than module functions so the worker can inject the model and tool
# registry — the real ones in production, the scripted ones in tests. Everything that touches the
# network, the filesystem or the clock lives here; the workflow calls nothing else.


@dataclass
class Activities:
    model: Model
    tools: ToolRegistry
    events: EventSink

    @activity.defn
    async def record_event(self, params: RecordEventInput) -> None:
        await self.events.record(
            run_id=uuid.UUID(params.run_id),
            seq=params.seq,
            kind=params.kind,
            step_position=params.step_position,
            payload=params.payload,
        )

    @activity.defn
    async def list_tools(self, servers: list[str]) -> dict[str, list[ToolSchema]]:
        return await self.tools.list_tools(servers)

    @activity.defn
    async def call_model(self, params: CallModelInput) -> ModelResponse:
        return await self.model.complete(params.messages, params.tools, params.model)

    @activity.defn
    async def call_tool(self, params: CallToolInput) -> ToolResult:
        call = params.call
        server, tool = split_qualified(call.name)
        # A tool that fails comes back as an error result, not an exception. Raising would retry
        # the activity and then fail the whole step, when the useful behaviour is to hand the
        # error to the model and let it try something else. Genuine infrastructure failures —
        # a dead MCP session — still raise from inside the registry and get retried.
        return await self.tools.call(server, tool, call.arguments, call.id)
