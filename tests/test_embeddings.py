import os
from types import SimpleNamespace

import pytest

from backend.config import get_settings
from backend.ingestion.embeddings import BudgetExceededError, EmbeddingError, OpenAIEmbedder

DIMS = 4


class FakeEmbeddingsAPI:
    """Stands in for client.embeddings. Records calls; can shuffle or corrupt responses."""

    def __init__(self, *, reverse=False, drop_one=False, dims=DIMS):
        self.calls: list[list[str]] = []
        self.reverse, self.drop_one, self.dims = reverse, drop_one, dims

    def create(self, *, model, input, dimensions):
        self.calls.append(input)
        data = [
            SimpleNamespace(index=i, embedding=[float(len(text))] * self.dims)
            for i, text in enumerate(input)
        ]
        if self.reverse:
            data.reverse()
        if self.drop_one:
            data.pop()
        return SimpleNamespace(data=data, usage=SimpleNamespace(total_tokens=len(input)))


def make_embedder(api=None, *, batch_size=2, max_tokens=10_000):
    api = api or FakeEmbeddingsAPI()
    client = SimpleNamespace(embeddings=api)
    embedder = OpenAIEmbedder(
        client,
        model="fake-model",
        dimensions=DIMS,
        batch_size=batch_size,
        max_tokens_per_run=max_tokens,
    )
    return embedder, api


def test_texts_are_sent_in_batches():
    embedder, api = make_embedder(batch_size=2)
    vectors = embedder.embed(["a", "bb", "ccc", "dddd", "eeeee"])

    assert [len(call) for call in api.calls] == [2, 2, 1]
    assert len(vectors) == 5


def test_output_order_follows_index_not_response_order():
    embedder, _ = make_embedder(FakeEmbeddingsAPI(reverse=True), batch_size=10)
    vectors = embedder.embed(["a", "bb", "ccc"])

    assert [v[0] for v in vectors] == [1.0, 2.0, 3.0]  # fake vector encodes text length


def test_missing_embedding_is_an_error():
    embedder, _ = make_embedder(FakeEmbeddingsAPI(drop_one=True))
    with pytest.raises(EmbeddingError, match="Expected 2 embeddings"):
        embedder.embed(["a", "b"])


def test_wrong_dimension_is_an_error():
    embedder, _ = make_embedder(FakeEmbeddingsAPI(dims=DIMS + 1))
    with pytest.raises(EmbeddingError, match="dim"):
        embedder.embed(["a"])


def test_budget_is_checked_before_any_api_call():
    embedder, api = make_embedder(max_tokens=5)
    with pytest.raises(BudgetExceededError):
        embedder.embed(["this sentence is definitely longer than five tokens"])
    assert api.calls == []


def test_empty_string_is_rejected_and_empty_list_is_free():
    embedder, api = make_embedder()
    assert embedder.embed([]) == []
    with pytest.raises(ValueError):
        embedder.embed(["ok", "  "])
    assert api.calls == []


@pytest.mark.integration
def test_real_openai_embeddings():
    """Costs a fraction of a cent. Run with: uv run pytest -m integration"""
    settings = get_settings()
    if settings.openai_api_key is None or os.environ.get("CI"):
        pytest.skip("needs OPENAI_API_KEY; never runs in CI")
    embedder = OpenAIEmbedder.from_settings(settings)
    solar, solar2, cake = embedder.embed(
        [
            "Solar panels turn sunlight into power.",
            "Photovoltaic cells generate electricity.",
            "Bake the cake for 30 minutes.",
        ]
    )

    def cosine(a, b):
        dot = sum(x * y for x, y in zip(a, b, strict=True))
        return dot / (sum(x * x for x in a) ** 0.5 * sum(y * y for y in b) ** 0.5)

    assert len(solar) == settings.embedding_dimensions
    assert cosine(solar, solar2) > cosine(solar, cake)
