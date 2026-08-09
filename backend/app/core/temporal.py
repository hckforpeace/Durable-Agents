from temporalio.client import Client

from app.core.config import settings

# One client per process, created on first use. Connecting is a network call, so doing it at import
# time would make the API refuse to start whenever Temporal happens to be down.
_client: Client | None = None


async def get_client() -> Client:
    global _client
    if _client is None:
        _client = await Client.connect(settings.temporal_address)
    return _client
