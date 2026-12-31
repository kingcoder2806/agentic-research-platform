"""Thin wrapper around a Pinecone serverless index: create, upsert, list IDs by prefix, delete.

Pinecone stores only vectors plus small filter metadata, keyed by chunk ID. Chunk text stays in
Postgres (decision D1).
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import batched
from typing import Any, Protocol

from pinecone import Pinecone, ServerlessSpec

from backend.config import Settings

logger = logging.getLogger(__name__)

DELETE_BATCH_SIZE = 1000  # Pinecone accepts at most 1000 IDs per delete request


class VectorStoreError(RuntimeError):
    pass


@dataclass(frozen=True)
class VectorMatch:
    id: str
    score: float  # cosine similarity: higher is more similar
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class VectorRecord:
    id: str
    values: list[float]
    metadata: dict[str, Any] = field(default_factory=dict)


class VectorStore(Protocol):
    """What the pipeline needs. Tests use an in-memory fake; production uses Pinecone."""

    def upsert(self, records: Sequence[VectorRecord]) -> None: ...

    def list_ids(self, prefix: str) -> list[str]: ...

    def delete(self, ids: Sequence[str]) -> None: ...

    def query(
        self, vector: list[float], *, top_k: int, filter: dict[str, Any] | None = None
    ) -> list[VectorMatch]: ...


def _client(settings: Settings) -> Pinecone:
    if settings.pinecone_api_key is None:
        raise VectorStoreError("PINECONE_API_KEY is not set (see .env.example)")
    return Pinecone(api_key=settings.pinecone_api_key.get_secret_value())


def ensure_index(settings: Settings) -> str:
    """Create the index if it doesn't exist (idempotent). Returns a short status message."""
    pc = _client(settings)
    name = settings.pinecone_index_name
    if pc.has_index(name):
        _check_dimension(pc, settings)
        return f"Index '{name}' already exists"
    pc.create_index(
        name=name,
        dimension=settings.embedding_dimensions,
        metric="cosine",
        spec=ServerlessSpec(cloud=settings.pinecone_cloud, region=settings.pinecone_region),
    )
    return (
        f"Created index '{name}' ({settings.embedding_dimensions} dims, cosine, "
        f"{settings.pinecone_cloud}/{settings.pinecone_region})"
    )


def _check_dimension(pc: Pinecone, settings: Settings) -> None:
    # A mismatch means every upsert would fail (or worse, a different model wrote this index).
    dimension = pc.describe_index(settings.pinecone_index_name).dimension
    if dimension != settings.embedding_dimensions:
        raise VectorStoreError(
            f"Index '{settings.pinecone_index_name}' has dimension {dimension}, but "
            f"EMBEDDING_DIMENSIONS={settings.embedding_dimensions}"
        )


class PineconeVectorStore:
    def __init__(self, index: Any, *, namespace: str, batch_size: int = 100):
        self.index = index
        self.namespace = namespace
        self.batch_size = batch_size

    @classmethod
    def from_settings(cls, settings: Settings) -> "PineconeVectorStore":
        pc = _client(settings)
        if not pc.has_index(settings.pinecone_index_name):
            raise VectorStoreError(
                f"Index '{settings.pinecone_index_name}' does not exist. "
                "Run: uv run python -m backend.cli create-index"
            )
        _check_dimension(pc, settings)
        return cls(pc.Index(settings.pinecone_index_name), namespace=settings.pinecone_namespace)

    def upsert(self, records: Sequence[VectorRecord]) -> None:
        if not records:
            return
        self.index.upsert(
            vectors=[{"id": r.id, "values": r.values, "metadata": r.metadata} for r in records],
            namespace=self.namespace,
            batch_size=self.batch_size,
            show_progress=False,
        )

    def list_ids(self, prefix: str) -> list[str]:
        # The SDK follows pagination tokens itself; each page holds up to 100 IDs.
        pages = self.index.list(prefix=prefix, namespace=self.namespace)
        return [item.id for page in pages for item in page.vectors]

    def delete(self, ids: Sequence[str]) -> None:
        for batch in batched(ids, DELETE_BATCH_SIZE):
            self.index.delete(ids=list(batch), namespace=self.namespace)

    def query(
        self, vector: list[float], *, top_k: int, filter: dict[str, Any] | None = None
    ) -> list[VectorMatch]:
        response = self.index.query(
            vector=vector,
            top_k=top_k,
            namespace=self.namespace,
            filter=filter,
            include_metadata=True,
        )
        return [VectorMatch(m.id, m.score, m.metadata or {}) for m in response.matches]
