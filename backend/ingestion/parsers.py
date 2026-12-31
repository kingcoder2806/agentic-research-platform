"""Step 3: turn raw file bytes into text sections that remember where they came from."""

import io
import re
from dataclasses import dataclass

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from backend.ingestion.source import SourceFile


class ParseError(ValueError):
    pass


@dataclass(frozen=True)
class Section:
    text: str
    page: int | None = None  # 1-based page number (PDF)
    heading: str | None = None  # nearest Markdown heading


_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
# Heading attributes used by MkDocs and others: "## Title { #anchor }" -> "Title".
_HEADING_ATTRIBUTES = re.compile(r"\s*\{\s*#[^}]*\}\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


def parse(source: SourceFile) -> list[Section]:
    match source.file_type:
        case "text":
            sections = [Section(_decode(source.data))]
        case "markdown":
            sections = _parse_markdown(_decode(source.data))
        case "pdf":
            sections = _parse_pdf(source.data)
        case _:
            raise ParseError(f"No parser for file type {source.file_type!r}")

    sections = [s for s in sections if s.text.strip()]
    if not sections:
        hint = " (scanned/image-only PDFs are not supported)" if source.file_type == "pdf" else ""
        raise ParseError(f"No extractable text in {source.source}{hint}")
    return sections


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")  # -sig strips a UTF-8 byte-order mark if present
    except UnicodeDecodeError as exc:
        raise ParseError("File is not valid UTF-8 text") from exc


def _parse_markdown(text: str) -> list[Section]:
    """Split on headings; each section carries its heading. Ignores '#' lines inside code fences."""
    sections: list[Section] = []
    heading: str | None = None
    lines: list[str] = []
    in_fence = False

    for line in text.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
        match = None if in_fence else _HEADING.match(line)
        if match:
            sections.append(Section("\n".join(lines), heading=heading))
            # The heading line itself is not kept in the text: the chunker prefixes every
            # chunk of this section with the heading (decision D9).
            heading, lines = _HEADING_ATTRIBUTES.sub("", match.group(2)), []
        else:
            lines.append(line)
    sections.append(Section("\n".join(lines), heading=heading))
    return sections


def _parse_pdf(data: bytes) -> list[Section]:
    try:
        reader = PdfReader(io.BytesIO(data))
        return [
            Section(page.extract_text() or "", page=number)
            for number, page in enumerate(reader.pages, start=1)
        ]
    except PdfReadError as exc:
        raise ParseError(f"Could not read PDF: {exc}") from exc
