"""Step 6: turn chunk texts into embedding vectors, in batches, within a token budget."""

import logging
from collections.abc import Sequence
from itertools import batched
from typing import Protocol

from openai import OpenAI

from backend.config import Settings
from backend.ingestion.tokens import count_tokens

logger = logging.getLogger(__name__)


class EmbeddingError(RuntimeError):
    pass


class BudgetExceededError(EmbeddingError):
    pass


class Embedder(Protocol):
    """Anything with this method can embed. Tests pass a fake; production uses OpenAIEmbedder."""

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class OpenAIEmbedder:
    def __init__(
        self,
        client: OpenAI,
        *,
        model: str,
        dimensions: int,
        batch_size: int,
        max_tokens_per_run: int,
    ):
        self.client = client
        self.model = model
        self.dimensions = dimensions
        self.batch_size = batch_size
        self.max_tokens_per_run = max_tokens_per_run

    @classmethod
    def from_settings(cls, settings: Settings) -> "OpenAIEmbedder":
        if settings.openai_api_key is None:
            raise EmbeddingError("OPENAI_API_KEY is not set (see .env.example)")
        client = OpenAI(
            api_key=settings.openai_api_key.get_secret_value(),
            # The SDK retries rate limits (429), 5xx and connection errors with exponential
            # backoff; we configure it instead of writing our own retry loop.
            max_retries=5,
            timeout=60.0,
        )
        return cls(
            client,
            model=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
            batch_size=settings.embedding_batch_size,
            max_tokens_per_run=settings.embedding_max_tokens_per_run,
        )

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        if any(not text.strip() for text in texts):
            raise ValueError("Cannot embed an empty string (the API rejects it)")

        # Budget guard: check the whole run before spending anything.
        estimated = sum(count_tokens(text) for text in texts)
        if estimated > self.max_tokens_per_run:
            raise BudgetExceededError(
                f"{estimated} tokens exceeds EMBEDDING_MAX_TOKENS_PER_RUN={self.max_tokens_per_run}"
            )

        vectors: list[list[float]] = []
        used_tokens = 0
        for batch in batched(texts, self.batch_size):
            response = self.client.embeddings.create(
                model=self.model, input=list(batch), dimensions=self.dimensions
            )
            vectors.extend(self._validated_vectors(response, expected=len(batch)))
            used_tokens += response.usage.total_tokens

        logger.info("Embedded %d texts with %s (%d tokens)", len(texts), self.model, used_tokens)
        return vectors

    def _validated_vectors(self, response, *, expected: int) -> list[list[float]]:
        # Never let a vector end up attached to the wrong chunk: check count, order, dimension.
        if len(response.data) != expected:
            raise EmbeddingError(f"Expected {expected} embeddings, got {len(response.data)}")
        items = sorted(response.data, key=lambda item: item.index)
        if [item.index for item in items] != list(range(expected)):
            raise EmbeddingError("Embedding response indexes do not match the inputs")
        for item in items:
            if len(item.embedding) != self.dimensions:
                raise EmbeddingError(
                    f"Expected {self.dimensions}-dim vectors, got {len(item.embedding)}"
                )
        return [item.embedding for item in items]
