import hashlib
import uuid

import pytest

from backend.ingestion.chunking import chunk_sections
from backend.ingestion.parsers import Section, parse
from backend.ingestion.source import load_source
from backend.ingestion.tokens import count_tokens

DOC_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
MAX, OVERLAP, MIN = 120, 20, 15


def chunk(sections, max_tokens=MAX, overlap_tokens=OVERLAP, min_tokens=MIN):
    return chunk_sections(
        DOC_ID,
        sections,
        max_tokens=max_tokens,
        overlap_tokens=overlap_tokens,
        min_tokens=min_tokens,
    )


def sentence(i: int) -> str:
    return f"Fact number {i} is that renewable plant {i} produces steady output."


def long_section(n_paragraphs: int = 12, heading: str | None = "Storage", page=None) -> Section:
    paragraphs = [" ".join(sentence(p * 10 + s) for s in range(4)) for p in range(n_paragraphs)]
    return Section("\n\n".join(paragraphs), page=page, heading=heading)


def test_every_chunk_of_a_markdown_section_starts_with_its_heading(fixtures_dir):
    chunks = chunk(parse(load_source(fixtures_dir / "sample.md")))

    assert chunks, "expected chunks"
    for c in chunks:
        assert c.text.startswith(f"{c.section}\n\n")
        assert c.text.count(c.section) == 1  # heading not duplicated


def test_pdf_chunks_never_cross_pages(fixtures_dir):
    chunks = chunk(parse(load_source(fixtures_dir / "sample.pdf")))

    assert [c.page for c in chunks] == [1, 2]
    assert "hydroelectric" in chunks[0].text and "geothermal" not in chunks[0].text


def test_long_section_respects_token_limit_and_keeps_all_text():
    section = long_section()
    chunks = chunk([section])

    assert len(chunks) > 1
    for c in chunks:
        assert c.token_count <= MAX + MIN  # MIN of slack only when a leftover is merged
    for i in range(12 * 10):
        if i % 10 < 4:
            assert any(sentence(i) in c.text for c in chunks), f"lost sentence {i}"


def test_consecutive_chunks_overlap():
    chunks = chunk([long_section()])

    for previous, nxt in zip(chunks, chunks[1:], strict=False):
        last_sentence = previous.text.rsplit(". ", 1)[-1]
        assert last_sentence in nxt.text


def test_no_overlap_when_disabled():
    chunks = chunk([long_section()], overlap_tokens=0)

    for i in range(12 * 10):
        if i % 10 < 4:
            assert sum(sentence(i) in c.text for c in chunks) == 1  # each sentence exactly once


def test_giant_paragraph_is_split_by_sentences():
    section = Section(" ".join(sentence(i) for i in range(60)))  # one paragraph, no blank lines
    chunks = chunk([section])

    assert len(chunks) > 1
    assert all(c.token_count <= MAX + MIN for c in chunks)


def test_giant_sentence_without_punctuation_is_hard_split():
    section = Section("word " * 1000)
    chunks = chunk([section], overlap_tokens=0)

    assert len(chunks) > 1
    assert all(c.token_count <= MAX + MIN for c in chunks)


def test_small_leftover_is_merged_into_previous_chunk():
    big = " ".join(["alpha"] * (MAX - 3))  # one paragraph that nearly fills a chunk
    section = Section(f"{big}\n\nTiny tail.")

    # Control: without merging, the tail spills into its own tiny chunk...
    assert len(chunk([section], overlap_tokens=0, min_tokens=0)) == 2
    # ...with merging, it is appended to the previous chunk.
    merged = chunk([section], overlap_tokens=0)
    assert len(merged) == 1
    assert merged[0].text.endswith("Tiny tail.")


def test_ids_hashes_and_counts():
    chunks = chunk([long_section()])

    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    for c in chunks:
        assert c.id == f"{DOC_ID}:{c.chunk_index}"
        assert c.content_hash == hashlib.sha256(c.text.encode()).hexdigest()
        assert c.token_count == count_tokens(c.text)


def test_chunking_is_deterministic():
    assert chunk([long_section()]) == chunk([long_section()])


@pytest.mark.parametrize("text", ["", "   \n\n  "])
def test_empty_sections_produce_no_chunks(text):
    assert chunk([Section(text)]) == []
