import io

import pytest
from pypdf import PdfWriter

from backend.ingestion.parsers import ParseError, parse
from backend.ingestion.source import load_source


def test_markdown_sections_keep_their_heading(fixtures_dir):
    sections = parse(load_source(fixtures_dir / "sample.md"))

    assert [s.heading for s in sections] == [
        "Solar Energy Basics",
        "How Photovoltaic Cells Work",
        "Storage",
    ]
    assert "photons" in sections[1].text


def test_hash_inside_code_fence_is_not_a_heading(fixtures_dir):
    sections = parse(load_source(fixtures_dir / "sample.md"))

    assert all("comment inside a code block" not in (s.heading or "") for s in sections)
    assert "comment inside a code block" in sections[1].text


def test_text_file_is_one_section(fixtures_dir):
    sections = parse(load_source(fixtures_dir / "sample.txt"))

    assert len(sections) == 1
    assert sections[0].page is None and sections[0].heading is None
    assert "Wind turbines" in sections[0].text


def test_pdf_keeps_page_numbers(fixtures_dir):
    sections = parse(load_source(fixtures_dir / "sample.pdf"))

    assert [s.page for s in sections] == [1, 2]
    assert "hydroelectric" in sections[0].text
    assert "geothermal" in sections[1].text


def test_pdf_without_text_is_rejected(tmp_path):
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)  # like a scanned page: no text layer
    buffer = io.BytesIO()
    writer.write(buffer)
    path = tmp_path / "scanned.pdf"
    path.write_bytes(buffer.getvalue())

    with pytest.raises(ParseError, match="No extractable text"):
        parse(load_source(path))


def test_corrupt_pdf_is_rejected(tmp_path):
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"this is not a pdf")
    with pytest.raises(ParseError):
        parse(load_source(path))


@pytest.mark.parametrize("content", [b"", b"   \n\n  "])
def test_empty_text_file_is_rejected(tmp_path, content):
    path = tmp_path / "empty.txt"
    path.write_bytes(content)
    with pytest.raises(ParseError):
        parse(load_source(path))


def test_non_utf8_text_is_rejected(tmp_path):
    path = tmp_path / "latin1.txt"
    path.write_bytes("café".encode("latin-1"))
    with pytest.raises(ParseError, match="UTF-8"):
        parse(load_source(path))


def test_heading_anchor_attributes_are_stripped(tmp_path):
    path = tmp_path / "doc.md"
    path.write_text(
        "# Dependencies { #dependencies }\n\nText.\n\n## First Steps {#first-steps}\n\nMore."
    )
    sections = parse(load_source(path))

    assert [s.heading for s in sections] == ["Dependencies", "First Steps"]
