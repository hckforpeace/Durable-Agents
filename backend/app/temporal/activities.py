import uuid
from dataclasses import dataclass

from temporalio import activity

from app.db.base import EventSink, InvocationStore
from app.domain.tools import split_qualified
from app.domain.types import ModelResponse, ToolResult, ToolSchema
from app.llm.base import Model
from app.mcp.base import ToolRegistry
from app.temporal.io import CallModelInput, CallToolInput, ListToolsInput, RecordEventInput

# Activities are methods rather than module functions so the worker can inject the model and tool
# registry — the real ones in production, the scripted ones in tests. Everything that touches the
# network, the filesystem or the clock lives here; the workflow calls nothing else.


@dataclass
class Activities:
    model: Model
    tools: ToolRegistry
    events: EventSink
    invocations: InvocationStore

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
    async def list_tools(self, params: ListToolsInput) -> dict[str, list[ToolSchema]]:
        return await self.tools.list_tools(params.servers, params.run_id, params.owner_id)

    @activity.defn
    async def call_model(self, params: CallModelInput) -> ModelResponse:
        return await self.model.complete(params.messages, params.tools, params.model)

    @activity.defn
    async def call_tool(self, params: CallToolInput) -> ToolResult:
        call = params.call
        server, tool = split_qualified(call.name)

        # At-least-once means this activity can run twice for one logical call — a retry after a
        # lost acknowledgement, or a worker that died mid-flight. The key is derived by the
        # workflow, so both attempts compute the same one and the second finds the first's result.
        #
        # This narrows the window rather than closing it: the tool runs before the row is written,
        # so a crash in between still repeats the side effect. Closing it entirely would need the
        # tool and the record to share a transaction, which no external MCP server can offer.
        if params.idempotency_key:
            cached = await self.invocations.lookup(params.idempotency_key)
            if cached is not None:
                activity.logger.info("tool.replayed", extra={"key": params.idempotency_key})
                return cached
        # A tool that fails comes back as an error result, not an exception. Raising would retry
        # the activity and then fail the whole step, when the useful behaviour is to hand the
        # error to the model and let it try something else. Genuine infrastructure failures —
        # a dead MCP session — still raise from inside the registry and get retried.
        result = await self.tools.call(
            server, tool, call.arguments, call.id, params.run_id, params.owner_id
        )

        if params.idempotency_key:
            await self.invocations.record(
                params.idempotency_key, uuid.UUID(params.run_id), call.name, result
            )
        return result
