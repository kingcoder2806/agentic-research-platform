"""Step 5: structure-aware chunking (decisions D7 and D9).

Each Section (a Markdown section or a PDF page) is chunked on its own, so a chunk never crosses
a section or page boundary. Within a section:
  1. split into paragraphs (blank lines);
  2. split a paragraph that is too long into sentences, and a sentence that is still too long
     by raw token count;
  3. pack the pieces greedily into chunks of up to `max_tokens`;
  4. start each new chunk with the previous chunk's last whole sentences (up to `overlap_tokens`);
  5. merge a final leftover smaller than `min_tokens` into the previous chunk.
Every chunk of a Markdown section starts with the section heading.
"""

import hashlib
import re
import uuid
from dataclasses import dataclass

from backend.ingestion.normalize import normalize_text
from backend.ingestion.parsers import Section
from backend.ingestion.tokens import count_tokens, get_encoding

_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
# Simple sentence boundary: ., ! or ? followed by whitespace. Imperfect ("e.g. this"), but
# a wrong split only moves a chunk boundary; it never loses text.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class ChunkDraft:
    """A chunk ready to be embedded and stored (not yet a database row)."""

    id: str  # "<document_id>:<chunk_index>", also the Pinecone vector ID
    document_id: uuid.UUID
    chunk_index: int
    text: str
    content_hash: str
    token_count: int
    page: int | None
    section: str | None


@dataclass(frozen=True)
class _Unit:
    """A paragraph, sentence or fragment that the packer treats as indivisible."""

    text: str
    new_paragraph: bool  # joined to the previous unit with "\n\n" (True) or " " (False)


def chunk_sections(
    document_id: uuid.UUID,
    sections: list[Section],
    *,
    max_tokens: int,
    overlap_tokens: int,
    min_tokens: int,
) -> list[ChunkDraft]:
    pieces: list[tuple[str, Section]] = []
    for section in sections:
        body = normalize_text(section.text)
        if not body:
            continue
        prefix = f"{section.heading}\n\n" if section.heading else ""
        # -1: tokens can merge differently at the join, so leave one token of slack.
        budget = max_tokens - count_tokens(prefix) - 1
        if budget < max_tokens // 2:  # an absurdly long heading must not crowd out the content
            prefix, budget = "", max_tokens
        for text in _chunk_body(body, budget, overlap_tokens, min_tokens):
            pieces.append((prefix + text, section))

    return [
        ChunkDraft(
            id=f"{document_id}:{index}",
            document_id=document_id,
            chunk_index=index,
            text=text,
            content_hash=hashlib.sha256(text.encode()).hexdigest(),
            token_count=count_tokens(text),
            page=section.page,
            section=section.heading,
        )
        for index, (text, section) in enumerate(pieces)
    ]


def _chunk_body(body: str, budget: int, overlap_tokens: int, min_tokens: int) -> list[str]:
    chunks: list[list[_Unit]] = []
    overlap_sizes: list[int] = []  # how many leading units of each chunk are overlap
    current: list[_Unit] = []
    current_overlap = 0

    for unit in _split_units(body, budget):
        if current and count_tokens(_join([*current, unit])) > budget:
            chunks.append(current)
            overlap_sizes.append(current_overlap)
            tail = _overlap_tail(current[-1], overlap_tokens)
            fits = tail and count_tokens(_join([*tail, unit])) <= budget
            current = tail if fits else []
            current_overlap = len(current)
        current.append(unit)
    chunks.append(current)
    overlap_sizes.append(current_overlap)

    # Merge a small final leftover into the previous chunk. This may push that chunk past the
    # budget by up to min_tokens: a slightly larger chunk beats a fragment with little context.
    if len(chunks) > 1:
        leftover = chunks[-1][overlap_sizes[-1] :]
        if count_tokens(_join(leftover)) < min_tokens:
            merged = chunks[-2] + leftover
            if count_tokens(_join(merged)) <= budget + min_tokens:
                chunks[-2:] = [merged]

    return [_join(chunk) for chunk in chunks]


def _split_units(body: str, budget: int) -> list[_Unit]:
    units: list[_Unit] = []
    for paragraph in _PARAGRAPH_BREAK.split(body):
        paragraph = paragraph.strip("\n")
        if not paragraph.strip():
            continue
        if count_tokens(paragraph) <= budget:
            units.append(_Unit(paragraph, new_paragraph=True))
            continue
        first = True
        for sentence in _SENTENCE_END.split(paragraph):
            for piece in _hard_split(sentence, budget):
                units.append(_Unit(piece, new_paragraph=first))
                first = False
    return units


def _hard_split(text: str, budget: int) -> list[str]:
    """Last resort for a 'sentence' longer than the budget (e.g. a huge table row)."""
    if count_tokens(text) <= budget:
        return [text]
    encoding = get_encoding()
    tokens = encoding.encode(text)
    pieces = (
        encoding.decode(tokens[i : i + budget]).strip() for i in range(0, len(tokens), budget)
    )
    return [piece for piece in pieces if piece]


def _overlap_tail(last_unit: _Unit, overlap_tokens: int) -> list[_Unit]:
    """The last whole sentences of a unit that fit in overlap_tokens (possibly none)."""
    if overlap_tokens <= 0:
        return []
    tail: list[str] = []
    for sentence in reversed(_SENTENCE_END.split(last_unit.text)):
        if count_tokens(" ".join([sentence, *tail])) > overlap_tokens:
            break
        tail.insert(0, sentence)
    return [_Unit(" ".join(tail), new_paragraph=True)] if tail else []


def _join(units: list[_Unit]) -> str:
    parts: list[str] = []
    for i, unit in enumerate(units):
        if i:
            parts.append("\n\n" if unit.new_paragraph else " ")
        parts.append(unit.text)
    return "".join(parts)
