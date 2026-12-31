"""Application configuration, loaded from environment variables (and an optional .env file)."""

from functools import lru_cache

from pydantic import SecretStr, model_validator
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

    # Chunking (decision D7). Sizes are in tokens, counted with the embedding model's tokenizer.
    chunk_max_tokens: int = 450
    chunk_overlap_tokens: int = 50
    chunk_min_tokens: int = 50  # smaller leftovers are merged into the previous chunk

    # Embeddings (decision D2). The Pinecone index dimension must equal embedding_dimensions.
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    embedding_batch_size: int = 100  # API allows up to 2048 inputs / 300k tokens per request
    embedding_max_tokens_per_run: int = 200_000  # budget guard: about $0.004 at $0.02 per 1M tokens

    # Pinecone (serverless). Free Starter plan: AWS us-east-1.
    pinecone_index_name: str = "research-platform"
    pinecone_cloud: str = "aws"
    pinecone_region: str = "us-east-1"
    pinecone_namespace: str = "documents"  # one namespace for now; per-user isolation comes in M6

    # Retrieval (M2)
    retrieval_top_k: int = 5
    context_max_tokens: int = 3000  # token budget for the evidence given to the LLM

    @model_validator(mode="after")
    def _check_chunk_sizes(self) -> "Settings":
        if not 0 <= self.chunk_overlap_tokens < self.chunk_max_tokens:
            raise ValueError("chunk_overlap_tokens must be >= 0 and < chunk_max_tokens")
        if not 0 <= self.chunk_min_tokens < self.chunk_max_tokens:
            raise ValueError("chunk_min_tokens must be >= 0 and < chunk_max_tokens")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance. Tests can override it via FastAPI dependency overrides."""
    return Settings()
