"""End-to-end ingestion against the real test Postgres, with fake embedder and vector store."""

import hashlib

import pytest
from sqlalchemy import select

from backend.config import Settings
from backend.ingestion.parsers import ParseError
from backend.ingestion.pipeline import IngestAction, ingest_file
from backend.ingestion.vector_store import VectorMatch
from backend.models import Chunk, Document, DocumentStatus

SETTINGS = Settings(
    _env_file=None, chunk_max_tokens=60, chunk_overlap_tokens=10, chunk_min_tokens=5
)


class FakeEmbedder:
    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def embed(self, texts):
        self.calls += 1
        if self.fail:
            raise RuntimeError("embedding API down")
        return [[hashlib.sha256(t.encode()).digest()[0] / 255.0] * 3 for t in texts]


class FakeVectorStore:
    """In-memory stand-in for Pinecone, with switches to fail at specific steps."""

    def __init__(self):
        self.vectors: dict[str, tuple[list[float], dict]] = {}
        self.fail_upsert = False
        self.fail_delete = False
        self.hidden: set[str] = set()  # stored but not yet visible to list() (eventual consistency)

    def upsert(self, records):
        if self.fail_upsert:
            raise ConnectionError("pinecone unavailable during upsert")
        for r in records:
            self.vectors[r.id] = (r.values, r.metadata)

    def list_ids(self, prefix):
        return sorted(i for i in self.vectors if i.startswith(prefix) and i not in self.hidden)

    def query(self, vector, *, top_k, filter=None):
        """Brute-force cosine similarity; supports the {"document_id": {"$in": [...]}} filter."""
        allowed = set(filter["document_id"]["$in"]) if filter else None
        scored = []
        for vector_id, (values, metadata) in self.vectors.items():
            if allowed is not None and metadata.get("document_id") not in allowed:
                continue
            dot = sum(a * b for a, b in zip(vector, values, strict=True))
            norm = (sum(a * a for a in vector) * sum(b * b for b in values)) ** 0.5
            scored.append(VectorMatch(vector_id, dot / norm if norm else 0.0, metadata))
        return sorted(scored, key=lambda m: m.score, reverse=True)[:top_k]

    def delete(self, ids):
        if self.fail_delete and ids:
            raise ConnectionError("pinecone unavailable during delete")
        for i in ids:
            self.vectors.pop(i, None)


def paragraphs(n: int) -> str:
    return "\n\n".join(
        f"Paragraph {i} explains how renewable plant {i} keeps the grid stable at night."
        for i in range(n)
    )


@pytest.fixture
def store():
    return FakeVectorStore()


def ingest(path, session, store, embedder=None):
    return ingest_file(
        path,
        session=session,
        embedder=embedder or FakeEmbedder(),
        vector_store=store,
        settings=SETTINGS,
    )


def pg_chunk_ids(session, document_id):
    return set(session.scalars(select(Chunk.id).where(Chunk.document_id == document_id)))


def assert_stores_agree(session, store, document_id):
    """The core M1 invariant: Postgres chunks and Pinecone vectors are the same set of IDs."""
    assert pg_chunk_ids(session, document_id) == set(store.list_ids(f"{document_id}:"))


def test_new_file_is_written_to_both_stores(db_session, store, tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text(paragraphs(6))

    result = ingest(path, db_session, store)

    assert result.action == IngestAction.NEW and result.chunk_count > 1
    document = db_session.get(Document, result.document_id)
    assert document.status == DocumentStatus.INDEXED
    assert_stores_agree(db_session, store, result.document_id)
    _, metadata = store.vectors[f"{result.document_id}:0"]
    assert metadata["document_id"] == str(result.document_id)
    assert "page" not in metadata  # None values are dropped (Pinecone rejects nulls)


def test_unchanged_file_is_skipped_without_embedding(db_session, store, tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text(paragraphs(6))
    first = ingest(path, db_session, store)
    embedder = FakeEmbedder()

    second = ingest(path, db_session, store, embedder)

    assert second.action == IngestAction.UNCHANGED
    assert second.chunk_count == first.chunk_count
    assert embedder.calls == 0  # no money spent on unchanged files
    assert_stores_agree(db_session, store, first.document_id)


def test_shrunk_file_replaces_chunks_and_deletes_stale_vectors(db_session, store, tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text(paragraphs(10))
    before = ingest(path, db_session, store)
    path.write_text(paragraphs(3))

    after = ingest(path, db_session, store)

    assert after.action == IngestAction.CHANGED
    assert after.chunk_count < before.chunk_count
    assert after.stale_vectors_deleted == before.chunk_count - after.chunk_count
    assert_stores_agree(db_session, store, after.document_id)


def test_upsert_failure_marks_failed_and_retry_recovers(db_session, store, tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text(paragraphs(6))
    store.fail_upsert = True

    with pytest.raises(ConnectionError):
        ingest(path, db_session, store)
    document = db_session.scalars(select(Document)).one()
    assert document.status == DocumentStatus.FAILED

    store.fail_upsert = False
    result = ingest(path, db_session, store)

    assert result.action == IngestAction.RETRY
    assert db_session.get(Document, result.document_id).status == DocumentStatus.INDEXED
    assert_stores_agree(db_session, store, result.document_id)


def test_crash_before_stale_delete_is_cleaned_up_on_retry(db_session, store, tmp_path):
    """Why we list IDs in Pinecone (option A): Postgres no longer knows the old IDs here."""
    path = tmp_path / "notes.txt"
    path.write_text(paragraphs(10))
    ingest(path, db_session, store)
    path.write_text(paragraphs(3))
    store.fail_delete = True

    with pytest.raises(ConnectionError):
        ingest(path, db_session, store)
    document = db_session.scalars(select(Document)).one()
    assert document.status == DocumentStatus.FAILED
    assert len(store.list_ids(f"{document.id}:")) > len(pg_chunk_ids(db_session, document.id))

    store.fail_delete = False
    result = ingest(path, db_session, store)

    assert result.action == IngestAction.RETRY
    assert result.stale_vectors_deleted > 0
    assert_stores_agree(db_session, store, document.id)


def test_embedding_failure_leaves_previous_version_untouched(db_session, store, tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text(paragraphs(6))
    original = ingest(path, db_session, store)
    old_hash = db_session.get(Document, original.document_id).content_hash
    old_vectors = dict(store.vectors)
    path.write_text(paragraphs(2))

    with pytest.raises(RuntimeError, match="embedding API down"):
        ingest(path, db_session, store, FakeEmbedder(fail=True))

    document = db_session.get(Document, original.document_id)
    assert document.content_hash == old_hash
    assert document.status == DocumentStatus.INDEXED  # old version still fully searchable
    assert len(pg_chunk_ids(db_session, document.id)) == original.chunk_count
    assert store.vectors == old_vectors


def test_unparseable_new_file_writes_nothing(db_session, store, tmp_path):
    path = tmp_path / "scan.pdf"
    path.write_bytes(b"not really a pdf")

    with pytest.raises(ParseError):
        ingest(path, db_session, store)

    assert db_session.scalars(select(Document)).all() == []
    assert store.vectors == {}


def test_ingesting_fixtures_twice_creates_no_duplicates(db_session, store, fixtures_dir):
    files = sorted(fixtures_dir.iterdir())
    first = [ingest(f, db_session, store) for f in files]
    second = [ingest(f, db_session, store) for f in files]

    assert all(r.action == IngestAction.NEW for r in first)
    assert all(r.action == IngestAction.UNCHANGED for r in second)
    total_chunks = len(db_session.scalars(select(Chunk.id)).all())
    assert total_chunks == sum(r.chunk_count for r in first) == len(store.vectors)
