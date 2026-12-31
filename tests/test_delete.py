"""Deleting a document from both stores (M1 step 10)."""

import uuid

import pytest
from sqlalchemy import select

from backend.cli import resolve_document_id
from backend.ingestion.pipeline import delete_document
from backend.models import Chunk, Document
from tests.test_pipeline import FakeVectorStore, ingest, paragraphs


@pytest.fixture
def store():
    return FakeVectorStore()


@pytest.fixture
def two_docs(db_session, store, tmp_path):
    keep, remove = tmp_path / "keep.txt", tmp_path / "remove.txt"
    keep.write_text(paragraphs(4))
    remove.write_text(paragraphs(6))
    return ingest(keep, db_session, store), ingest(remove, db_session, store)


def chunk_count(session, document_id):
    return len(session.scalars(select(Chunk.id).where(Chunk.document_id == document_id)).all())


def test_delete_removes_document_from_both_stores_only(db_session, store, two_docs):
    keep, remove = two_docs

    result = delete_document(remove.document_id, session=db_session, vector_store=store)

    assert result.found and result.vectors_deleted == remove.chunk_count
    assert db_session.get(Document, remove.document_id) is None
    assert chunk_count(db_session, remove.document_id) == 0  # cascaded
    assert store.list_ids(f"{remove.document_id}:") == []
    # The other document is untouched in both stores.
    assert chunk_count(db_session, keep.document_id) == keep.chunk_count
    assert len(store.list_ids(f"{keep.document_id}:")) == keep.chunk_count


def test_delete_is_idempotent(db_session, store, two_docs):
    _, remove = two_docs
    delete_document(remove.document_id, session=db_session, vector_store=store)

    again = delete_document(remove.document_id, session=db_session, vector_store=store)

    assert not again.found and again.vectors_deleted == 0


def test_failed_vector_delete_keeps_postgres_so_retry_can_finish(db_session, store, two_docs):
    _, remove = two_docs
    store.fail_delete = True

    with pytest.raises(ConnectionError):
        delete_document(remove.document_id, session=db_session, vector_store=store)
    # Postgres still knows the document and its chunk IDs: nothing is orphaned.
    assert db_session.get(Document, remove.document_id) is not None
    assert chunk_count(db_session, remove.document_id) == remove.chunk_count

    store.fail_delete = False
    result = delete_document(remove.document_id, session=db_session, vector_store=store)

    assert result.found
    assert db_session.get(Document, remove.document_id) is None
    assert store.list_ids(f"{remove.document_id}:") == []


def test_vectors_not_yet_listed_are_still_deleted(db_session, store, two_docs):
    """Pinecone's list() can lag behind recent writes; Postgres chunk IDs cover the gap."""
    _, remove = two_docs
    store.hidden = {f"{remove.document_id}:0"}

    delete_document(remove.document_id, session=db_session, vector_store=store)

    assert not any(i.startswith(f"{remove.document_id}:") for i in store.vectors)


def test_orphan_vectors_without_postgres_record_are_cleaned_up(db_session, store):
    orphan_doc = uuid.uuid4()
    store.vectors = {f"{orphan_doc}:{i}": ([0.0], {}) for i in range(3)}

    result = delete_document(orphan_doc, session=db_session, vector_store=store)

    assert not result.found and result.vectors_deleted == 3
    assert store.vectors == {}


def test_delete_by_path_works_after_file_is_removed(db_session, store, two_docs, tmp_path):
    _, remove = two_docs
    (tmp_path / "remove.txt").unlink()  # the file is gone from disk

    document_id = resolve_document_id(str(tmp_path / "remove.txt"))

    assert document_id == remove.document_id
    assert resolve_document_id(str(remove.document_id)) == remove.document_id
