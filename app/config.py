from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Multi-Agent Production API"
    environment: str = "development"
    redis_url: str = "redis://localhost:6379/0"
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4o-mini"
    phoenix_collector_endpoint: str = "http://localhost:6006/v1/traces"
    phoenix_project_name: str = "ai-coder-house-agent-api"
    tracing_enabled: bool = True
    job_ttl_seconds: int = 86_400
    worker_count: int = 2
    max_queue_size: int = 100


@lru_cache
def get_settings() -> Settings:
    return Settings()
