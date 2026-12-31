"""Steps 2-4 of M2: embed the question, find the top-k chunk vectors, load their text from Postgres.

Pinecone returns IDs, scores and metadata only; the text comes from Postgres (decision D1).
A match is dropped if Postgres has no such chunk (orphan vector) or if its content hash differs
from the one stored with the vector (the vector was computed from an older version of the text).
"""

import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.ingestion.embeddings import Embedder
from backend.ingestion.vector_store import VectorStore
from backend.models import Chunk, Document

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    document_id: uuid.UUID
    source: str
    text: str
    score: float
    page: int | None
    section: str | None


def search(
    query: str,
    *,
    session: Session,
    embedder: Embedder,
    vector_store: VectorStore,
    top_k: int,
    document_ids: list[uuid.UUID] | None = None,
) -> list[RetrievedChunk]:
    if not query.strip():
        raise ValueError("Query must not be empty")
    if top_k < 1:
        raise ValueError("top_k must be at least 1")

    # The question must be embedded with the same model as the chunks: vectors from different
    # models live in different spaces and their similarities are meaningless.
    [query_vector] = embedder.embed([query])
    metadata_filter = (
        {"document_id": {"$in": [str(d) for d in document_ids]}} if document_ids else None
    )
    matches = vector_store.query(query_vector, top_k=top_k, filter=metadata_filter)
    if not matches:
        return []

    rows = session.execute(
        select(Chunk, Document.source).join(Document).where(Chunk.id.in_([m.id for m in matches]))
    ).all()
    by_id = {chunk.id: (chunk, source) for chunk, source in rows}

    results: list[RetrievedChunk] = []
    for match in matches:  # keep Pinecone's ranking order
        found = by_id.get(match.id)
        if found is None:
            logger.warning("Dropping orphan vector %s (no chunk in Postgres)", match.id)
            continue
        chunk, source = found
        if match.metadata.get("content_hash") != chunk.content_hash:
            logger.warning("Dropping stale vector %s (content hash mismatch)", match.id)
            continue
        results.append(
            RetrievedChunk(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                source=source,
                text=chunk.text,
                score=match.score,
                page=chunk.page,
                section=chunk.section,
            )
        )
    return results
