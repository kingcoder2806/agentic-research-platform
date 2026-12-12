"""Application configuration, loaded from environment variables (and an optional .env file)."""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "agentic-research-platform"
    app_env: str = "development"
    log_level: str = "INFO"

    # Provider credentials are optional until a milestone actually uses them (M1+).
    # SecretStr keeps them out of reprs and logs.
    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    pinecone_api_key: SecretStr | None = None

    database_url: str = "postgresql+psycopg://localhost:5432/research_platform"


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance. Tests can override it via FastAPI dependency overrides."""
    return Settings()
