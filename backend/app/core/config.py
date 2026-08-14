from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://durable:changeme@localhost:5432/durable_agents_dev"

    temporal_address: str = "localhost:7233"
    temporal_task_queue: str = "durable-agents"

    mcp_sandbox_root: Path = Path("../sandbox")
    mcp_bin_dir: Path = Path("../mcp-servers/node_modules/.bin")

    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_model: str = "gemini-3.5-flash-lite"


settings = Settings()
