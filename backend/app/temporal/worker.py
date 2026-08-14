import asyncio

import structlog
from temporalio.client import Client
from temporalio.worker import Worker

from app.core.config import settings
from app.core.db import SessionMaker
from app.db.invocations import ToolInvocationStore
from app.db.projection import RunProjection
from app.llm.gemini import GeminiModel
from app.mcp.client import McpToolRegistry
from app.mcp.servers import default_servers
from app.temporal.activities import Activities
from app.temporal.workflows import HarnessWorkflow

log = structlog.get_logger()


async def main() -> None:
    client = await Client.connect(settings.temporal_address)

    tools = McpToolRegistry(default_servers(settings.mcp_sandbox_root, settings.mcp_bin_dir))
    await tools.start()

    activities = Activities(
        model=GeminiModel(),
        tools=tools,
        events=RunProjection(SessionMaker),
        invocations=ToolInvocationStore(SessionMaker),
    )

    try:
        async with Worker(
            client,
            task_queue=settings.temporal_task_queue,
            workflows=[HarnessWorkflow],
            activities=[
                activities.list_tools,
                activities.call_model,
                activities.call_tool,
                activities.record_event,
            ],
        ):
            log.info(
                "worker.started",
                queue=settings.temporal_task_queue,
                address=settings.temporal_address,
                servers=list(tools.configs),
            )
            await asyncio.Future()
    finally:
        await tools.stop()


if __name__ == "__main__":
    asyncio.run(main())
