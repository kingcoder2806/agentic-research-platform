import pytest

from backend.ingestion.pipeline import IngestAction, classify
from backend.ingestion.source import load_source
from backend.models import Document, DocumentStatus


def _store(session, source, *, content_hash=None, status=DocumentStatus.INDEXED):
    session.add(
        Document(
            id=source.document_id,
            source=source.source,
            file_type=source.file_type,
            content_hash=content_hash or source.content_hash,
            status=status,
        )
    )
    session.commit()


def test_unknown_file_is_new(db_session, fixtures_dir):
    assert classify(db_session, load_source(fixtures_dir / "sample.md")) == IngestAction.NEW


def test_same_bytes_already_indexed_is_unchanged(db_session, fixtures_dir):
    source = load_source(fixtures_dir / "sample.md")
    _store(db_session, source)
    assert classify(db_session, source) == IngestAction.UNCHANGED


def test_different_bytes_is_changed(db_session, fixtures_dir):
    source = load_source(fixtures_dir / "sample.md")
    _store(db_session, source, content_hash="0" * 64)
    assert classify(db_session, source) == IngestAction.CHANGED


@pytest.mark.parametrize("status", [DocumentStatus.PENDING, DocumentStatus.FAILED])
def test_unfinished_previous_attempt_is_retried(db_session, fixtures_dir, status):
    source = load_source(fixtures_dir / "sample.md")
    _store(db_session, source, status=status)
    assert classify(db_session, source) == IngestAction.RETRY
