import uuid
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://durable:changeme@localhost:5432/durable_agents_dev"

    temporal_address: str = "localhost:7233"
    temporal_task_queue: str = "durable-agents"

    mcp_sandbox_root: Path = Path("../sandbox")
    mcp_bin_dir: Path = Path("../mcp-servers/node_modules/.bin")

    supabase_url: str = ""

    # Only the owner_id migration still reads this: it is what rows authored before there was
    # anyone to log in as were backfilled with.
    dev_owner_id: uuid.UUID = uuid.UUID("00000000-0000-0000-0000-000000000001")

    gateway_url: str = "http://localhost:8100"
    gateway_service_token: str = ""
    # tmpfs, not /tmp: a plaintext refresh token plus the client secret on a persistent filesystem
    # is the weakest point of the BYOK handoff, and this at least keeps it off disk.
    gateway_mcp_home_root: Path = Path("/dev/shm/durable-agents")
    # One Node process per active user. Unbounded, that is how the box runs out of memory.
    gateway_max_sessions: int = 50
    gateway_idle_seconds: int = 600

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/connections/gmail/callback"

    # Comma-separated Fernet keys, newest first. No default: see app/core/crypto.py.
    token_encryption_keys: str = ""

    frontend_url: str = "http://localhost:5173"

    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_model: str = "gemini-3.5-flash-lite"


settings = Settings()
