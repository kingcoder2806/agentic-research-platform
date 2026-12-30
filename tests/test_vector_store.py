import os
import time
import uuid

import pytest

from backend.config import get_settings
from backend.ingestion.vector_store import PineconeVectorStore, VectorRecord


def wait_for(condition, timeout=60.0, interval=2.0):
    """Serverless Pinecone is eventually consistent: writes appear in list() after a delay."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(interval)
    return False


@pytest.mark.integration
def test_real_pinecone_upsert_list_by_prefix_and_delete():
    """Free on the Starter plan. Run with: uv run pytest -m integration"""
    settings = get_settings()
    if settings.pinecone_api_key is None or os.environ.get("CI"):
        pytest.skip("needs PINECONE_API_KEY; never runs in CI")
    real = PineconeVectorStore.from_settings(settings)
    store = PineconeVectorStore(real.index, namespace=f"test-{uuid.uuid4().hex[:8]}")
    doc, other = "doc-a", "doc-ab"  # "doc-a:" must not match "doc-ab:..."
    vector = [0.1] * settings.embedding_dimensions
    try:
        store.upsert([VectorRecord(f"{doc}:{i}", vector) for i in range(3)])
        store.upsert([VectorRecord(f"{other}:0", vector)])
        assert wait_for(lambda: len(store.list_ids(f"{doc}:")) == 3)
        assert set(store.list_ids(f"{doc}:")) == {f"{doc}:{i}" for i in range(3)}

        store.delete([f"{doc}:1", f"{doc}:2"])
        assert wait_for(lambda: store.list_ids(f"{doc}:") == [f"{doc}:0"])
        assert wait_for(lambda: store.list_ids(f"{other}:") == [f"{other}:0"])
    finally:
        store.index.delete(delete_all=True, namespace=store.namespace)
