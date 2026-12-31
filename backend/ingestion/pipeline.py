"""Ingestion pipeline: file -> Postgres (source of truth) + Pinecone (vectors).

Order of operations for one file (decisions D1, D8, D10):
  1. load + classify; skip if UNCHANGED
  2. parse -> chunk -> embed            (nothing written yet: a failure here changes nothing)
  3. Postgres, one transaction: document row (status=pending) + replace its chunk rows
  4. Pinecone: upsert new vectors, then delete stale ones found by listing the ID prefix
  5. Postgres: status=indexed            (any failure in step 4 -> status=failed, re-raise)

Deletion (decision D11) runs in the opposite order: Pinecone vectors first, then Postgres rows,
so Postgres keeps the record of what still has to be cleaned up until the vectors are gone.
"""

import logging
import uuid
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.ingestion.chunking import ChunkDraft, chunk_sections
from backend.ingestion.embeddings import Embedder
from backend.ingestion.parsers import parse
from backend.ingestion.source import SourceFile, load_source
from backend.ingestion.vector_store import VectorRecord, VectorStore
from backend.models import Chunk, Document, DocumentStatus

logger = logging.getLogger(__name__)


class IngestAction(StrEnum):
    NEW = "new"  # never seen this path: ingest it
    UNCHANGED = "unchanged"  # same bytes and fully indexed: skip (idempotency)
    CHANGED = "changed"  # same path, different bytes: replace old chunks
    RETRY = "retry"  # same bytes, but last attempt didn't finish: run again


@dataclass(frozen=True)
class IngestResult:
    document_id: uuid.UUID
    source: str
    action: IngestAction
    chunk_count: int
    stale_vectors_deleted: int = 0


@dataclass(frozen=True)
class DeleteResult:
    document_id: uuid.UUID
    source: str | None  # None if Postgres had no record of the document
    found: bool
    vectors_deleted: int


def classify(session: Session, source: SourceFile) -> IngestAction:
    existing = session.get(Document, source.document_id)
    if existing is None:
        return IngestAction.NEW
    if existing.content_hash != source.content_hash:
        return IngestAction.CHANGED
    if existing.status != DocumentStatus.INDEXED:
        # Without this check, a run that crashed halfway would be skipped forever.
        return IngestAction.RETRY
    return IngestAction.UNCHANGED


def ingest_file(
    path: str | Path,
    *,
    session: Session,
    embedder: Embedder,
    vector_store: VectorStore,
    settings: Settings,
) -> IngestResult:
    source = load_source(path)
    action = classify(session, source)
    if action == IngestAction.UNCHANGED:
        count = session.scalar(
            select(func.count()).select_from(Chunk).where(Chunk.document_id == source.document_id)
        )
        return IngestResult(source.document_id, source.source, action, count or 0)

    # Step 2: all the work that can fail, before anything is written.
    chunks = chunk_sections(
        source.document_id,
        parse(source),
        max_tokens=settings.chunk_max_tokens,
        overlap_tokens=settings.chunk_overlap_tokens,
        min_tokens=settings.chunk_min_tokens,
    )
    vectors = embedder.embed([chunk.text for chunk in chunks])

    # Step 3: Postgres first, marked pending, so an interrupted run is visible and retried.
    _save_document_and_chunks(session, source, chunks)

    # Step 4: Pinecone.
    try:
        vector_store.upsert([_to_record(c, v) for c, v in zip(chunks, vectors, strict=True)])
        new_ids = {chunk.id for chunk in chunks}
        # The trailing ":" stops document "abc" from matching document "abcd".
        stale = [
            vector_id
            for vector_id in vector_store.list_ids(prefix=f"{source.document_id}:")
            if vector_id not in new_ids
        ]
        vector_store.delete(stale)
    except Exception:
        _set_status(session, source.document_id, DocumentStatus.FAILED)
        logger.exception("Vector store update failed for %s; marked failed", source.source)
        raise

    # Step 5: both stores agree.
    _set_status(session, source.document_id, DocumentStatus.INDEXED)
    logger.info("Ingested %s (%s): %d chunks", source.source, action, len(chunks))
    return IngestResult(source.document_id, source.source, action, len(chunks), len(stale))


def delete_document(
    document_id: uuid.UUID, *, session: Session, vector_store: VectorStore
) -> DeleteResult:
    """Remove a document from both stores. Idempotent: safe to re-run after any failure."""
    document = session.get(Document, document_id)
    pg_ids = set(session.scalars(select(Chunk.id).where(Chunk.document_id == document_id)))
    # Union of both views: list() is eventually consistent and can miss vectors written moments
    # ago, while Postgres can miss vectors orphaned by an earlier crash. Deleting an ID that
    # doesn't exist is a no-op in Pinecone, so over-asking is harmless.
    ids = sorted(pg_ids | set(vector_store.list_ids(prefix=f"{document_id}:")))

    # Step 1: vectors. If this fails, Postgres is untouched and still lists the chunk IDs,
    # so re-running delete finds them again.
    vector_store.delete(ids)

    # Step 2: Postgres. Chunk rows go with the document (ON DELETE CASCADE).
    source = document.source if document else None
    if document is not None:
        session.delete(document)
        session.commit()
    logger.info("Deleted %s (%s): %d vector IDs removed", document_id, source, len(ids))
    return DeleteResult(document_id, source, document is not None, len(ids))


def _save_document_and_chunks(
    session: Session, source: SourceFile, chunks: list[ChunkDraft]
) -> None:
    """One transaction: upsert the document row and replace all of its chunks."""
    try:
        document = session.get(Document, source.document_id)
        if document is None:
            document = Document(id=source.document_id, source=source.source)
            session.add(document)
        document.file_type = source.file_type
        document.content_hash = source.content_hash
        document.status = DocumentStatus.PENDING

        session.execute(delete(Chunk).where(Chunk.document_id == source.document_id))
        session.add_all(
            Chunk(
                id=c.id,
                document_id=c.document_id,
                chunk_index=c.chunk_index,
                text=c.text,
                content_hash=c.content_hash,
                token_count=c.token_count,
                page=c.page,
                section=c.section,
            )
            for c in chunks
        )
        session.commit()
    except Exception:
        session.rollback()  # the old version (rows and status) is left untouched
        raise


def _set_status(session: Session, document_id: uuid.UUID, status: str) -> None:
    session.get_one(Document, document_id).status = status
    session.commit()


def _to_record(chunk: ChunkDraft, values: list[float]) -> VectorRecord:
    metadata = {
        "document_id": str(chunk.document_id),
        "chunk_index": chunk.chunk_index,
        # Lets a reader detect a vector that no longer matches the chunk text in Postgres.
        "content_hash": chunk.content_hash,
        "page": chunk.page,
        "section": chunk.section,
    }
    # Pinecone rejects null metadata values, so drop missing ones (e.g. page for Markdown).
    return VectorRecord(
        chunk.id, values, {key: value for key, value in metadata.items() if value is not None}
    )
