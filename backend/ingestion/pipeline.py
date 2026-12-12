"""Ingestion pipeline. Interval 1 implements step 2: decide what to do with a file."""

from enum import StrEnum

from sqlalchemy.orm import Session

from backend.ingestion.source import SourceFile
from backend.models import Document, DocumentStatus


class IngestAction(StrEnum):
    NEW = "new"  # never seen this path: ingest it
    UNCHANGED = "unchanged"  # same bytes and fully indexed: skip (idempotency)
    CHANGED = "changed"  # same path, different bytes: replace old chunks
    RETRY = "retry"  # same bytes, but last attempt didn't finish: run again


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
