"""Step 1: read a file and fingerprint it."""

import hashlib
import uuid
from dataclasses import dataclass
from pathlib import Path

SUPPORTED_TYPES = {".md": "markdown", ".markdown": "markdown", ".txt": "text", ".pdf": "pdf"}

# Fixed namespace so uuid5(namespace, path) is stable across runs and machines.
DOCUMENT_NAMESPACE = uuid.UUID("6f1c3a52-9a7e-4d1b-8c2e-3b5f0a9d7e41")


class UnsupportedFileError(ValueError):
    pass


@dataclass(frozen=True)
class SourceFile:
    document_id: uuid.UUID
    source: str  # absolute path
    file_type: str
    content_hash: str
    data: bytes


def document_id_for(source: str) -> uuid.UUID:
    """Identity is the file path (decision D6): same path -> same document ID."""
    return uuid.uuid5(DOCUMENT_NAMESPACE, source)


def load_source(path: str | Path) -> SourceFile:
    resolved = Path(path).expanduser().resolve()
    file_type = SUPPORTED_TYPES.get(resolved.suffix.lower())
    if file_type is None:
        raise UnsupportedFileError(f"Unsupported file type: {resolved.suffix or '(none)'}")
    data = resolved.read_bytes()  # raises FileNotFoundError for missing files
    return SourceFile(
        document_id=document_id_for(str(resolved)),
        source=str(resolved),
        file_type=file_type,
        content_hash=hashlib.sha256(data).hexdigest(),
        data=data,
    )
