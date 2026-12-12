import pytest

from backend.ingestion.source import UnsupportedFileError, load_source


def test_same_path_gives_same_document_id(fixtures_dir, monkeypatch):
    absolute = load_source(fixtures_dir / "sample.md")
    monkeypatch.chdir(fixtures_dir)
    relative = load_source("sample.md")  # different spelling of the same file

    assert absolute.document_id == relative.document_id
    assert absolute.source == relative.source


def test_different_paths_give_different_ids(fixtures_dir):
    assert load_source(fixtures_dir / "sample.md").document_id != (
        load_source(fixtures_dir / "sample.txt").document_id
    )


def test_hash_changes_when_content_changes_but_id_does_not(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("version one")
    first = load_source(path)
    path.write_text("version two")
    second = load_source(path)

    assert first.document_id == second.document_id
    assert first.content_hash != second.content_hash
    assert len(first.content_hash) == 64  # SHA-256 hex


def test_unsupported_extension_is_rejected(tmp_path):
    path = tmp_path / "data.xlsx"
    path.write_bytes(b"x")
    with pytest.raises(UnsupportedFileError):
        load_source(path)


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_source(tmp_path / "missing.txt")
