"""Retrieval (M2 steps 2-4) against the real test Postgres and an in-memory vector store."""

import pytest
from sqlalchemy import select

from backend.models import Chunk
from backend.retrieval.search import search
from tests.test_pipeline import FakeVectorStore, ingest

TOPICS = ("solar", "wind", "battery")


class TopicEmbedder:
    """Tiny deterministic 'embedding': how often each topic word appears (plus a constant so no
    vector is all zeros). Texts about the same topic get similar vectors, like a real model."""

    def __init__(self):
        self.calls = 0

    def embed(self, texts):
        self.calls += 1
        return [[float(t.lower().count(w)) for w in TOPICS] + [0.1] for t in texts]


@pytest.fixture
def store():
    return FakeVectorStore()


@pytest.fixture
def corpus(db_session, store, tmp_path):
    docs = {
        "solar.txt": "Solar panels turn solar energy into power. Solar cells use silicon.",
        "wind.txt": "Wind turbines capture wind. Offshore wind farms are large.",
        "battery.txt": "A battery stores energy. Battery packs smooth demand at night.",
    }
    results = {}
    for name, text in docs.items():
        path = tmp_path / name
        path.write_text(text)
        results[name] = ingest(path, db_session, store, TopicEmbedder())
    return results


def run(query, session, store, **kwargs):
    kwargs.setdefault("top_k", 3)
    return search(query, session=session, embedder=TopicEmbedder(), vector_store=store, **kwargs)


def test_best_match_comes_first_with_text_from_postgres(db_session, store, corpus):
    results = run("tell me about wind", db_session, store)

    assert results[0].document_id == corpus["wind.txt"].document_id
    assert "Wind turbines" in results[0].text  # text is loaded from Postgres, not Pinecone
    assert results[0].source.endswith("wind.txt")
    assert [r.score for r in results] == sorted((r.score for r in results), reverse=True)


def test_top_k_limits_results(db_session, store, corpus):
    assert len(run("energy", db_session, store, top_k=2)) == 2


def test_document_filter_restricts_results(db_session, store, corpus):
    battery_id = corpus["battery.txt"].document_id

    results = run("wind", db_session, store, document_ids=[battery_id])

    assert results and all(r.document_id == battery_id for r in results)


def test_orphan_vector_is_dropped(db_session, store, corpus):
    store.vectors["orphan:0"] = ([0.0, 9.0, 0.0, 0.1], {"content_hash": "x"})  # very "windy"

    results = run("wind", db_session, store)

    assert "orphan:0" not in [r.chunk_id for r in results]
    assert results[0].document_id == corpus["wind.txt"].document_id


def test_vector_with_stale_content_hash_is_dropped(db_session, store, corpus):
    wind_chunk = db_session.scalars(
        select(Chunk).where(Chunk.document_id == corpus["wind.txt"].document_id)
    ).first()
    values, metadata = store.vectors[wind_chunk.id]
    store.vectors[wind_chunk.id] = (values, {**metadata, "content_hash": "old-version"})

    results = run("wind", db_session, store)

    assert wind_chunk.id not in [r.chunk_id for r in results]


def test_empty_index_returns_nothing(db_session, store):
    assert run("anything", db_session, store) == []


@pytest.mark.parametrize("query", ["", "   "])
def test_empty_query_is_rejected_before_any_api_call(db_session, store, query):
    with pytest.raises(ValueError):
        run(query, db_session, store)
