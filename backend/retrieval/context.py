"""Step 5 of M2: turn retrieved chunks into a bounded, labelled evidence block for the LLM.

Each chunk gets a short label (S1, S2, ...) that the model cites. Labels are mapped back to real
chunk IDs after generation, so the model never has to copy long IDs (and can't invent valid ones).

Retrieved text is untrusted data: it is wrapped in <source> tags, and any tag-like text inside a
chunk is neutralised so a document can't close its own block and pose as instructions.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from backend.ingestion.tokens import count_tokens
from backend.retrieval.search import RetrievedChunk

_SOURCE_TAG = re.compile(r"</?\s*source\b", re.IGNORECASE)


@dataclass(frozen=True)
class LabelledSource:
    label: str  # "S1", "S2", ...
    chunk: RetrievedChunk


@dataclass(frozen=True)
class Context:
    text: str
    sources: list[LabelledSource]
    token_count: int


def build_context(chunks: list[RetrievedChunk], *, max_tokens: int) -> Context:
    """Add chunks in ranking order while they fit in max_tokens.

    A chunk that doesn't fit is skipped (not truncated: half a passage can mislead), and smaller
    lower-ranked chunks may still be added after it.
    """
    blocks: list[str] = []
    sources: list[LabelledSource] = []
    used = 0
    for chunk in chunks:
        label = f"S{len(sources) + 1}"
        block = _format_block(label, chunk)
        cost = count_tokens(block)
        if used + cost > max_tokens:
            continue
        blocks.append(block)
        sources.append(LabelledSource(label, chunk))
        used += cost
    return Context(text="\n\n".join(blocks), sources=sources, token_count=used)


def display_source(source: str) -> str:
    """Path relative to the current directory when possible, for compact citations."""
    try:
        return str(Path(source).relative_to(Path.cwd()))
    except ValueError:
        return source


def _format_block(label: str, chunk: RetrievedChunk) -> str:
    location = f' page="{chunk.page}"' if chunk.page else ""
    section = f' section="{_attr(chunk.section)}"' if chunk.section else ""
    text = _SOURCE_TAG.sub(lambda m: m.group(0).replace("<", "&lt;"), chunk.text)
    return (
        f'<source id="{label}" document="{_attr(display_source(chunk.source))}"'
        f"{section}{location}>\n{text}\n</source>"
    )


def _attr(value: str) -> str:
    return value.replace('"', "'")
