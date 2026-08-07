import asyncio

from temporalio.client import Client
from temporalio.worker import Worker

from app.core.config import settings
from app.llm.scripted import ScriptedModel
from app.mcp.fake import FakeToolRegistry
from app.temporal.activities import Activities
from app.temporal.workflows import HarnessWorkflow


async def main() -> None:
    client = await Client.connect(settings.temporal_address)

    # Placeholders until the MCP client lands in step 7 and the Gemini adapter in step 8. The
    # worker is wired end to end now so the workflow can be exercised against the test doubles.
    activities = Activities(model=ScriptedModel(), tools=FakeToolRegistry())

    async with Worker(
        client,
        task_queue=settings.temporal_task_queue,
        workflows=[HarnessWorkflow],
        activities=[activities.list_tools, activities.call_model, activities.call_tool],
    ):
        print(f"worker polling {settings.temporal_task_queue} at {settings.temporal_address}")
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
