"""Command-line interface for ingestion (HTTP endpoints come in M6).

uv run python -m backend.cli create-index
uv run python -m backend.cli ingest tests/fixtures            # files or folders
uv run python -m backend.cli list
uv run python -m backend.cli show <document_id>
"""

import argparse
import logging
import sys
import uuid
from pathlib import Path

from sqlalchemy import func, select

from backend.config import get_settings
from backend.db import SessionLocal
from backend.ingestion.embeddings import OpenAIEmbedder
from backend.ingestion.pipeline import delete_document, ingest_file
from backend.ingestion.source import SUPPORTED_TYPES, document_id_for
from backend.ingestion.vector_store import PineconeVectorStore, ensure_index
from backend.models import Chunk, Document
from backend.retrieval.context import build_context, display_source
from backend.retrieval.search import search


def _expand(paths: list[str]) -> list[Path]:
    files: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            files += sorted(
                p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_TYPES
            )
        else:
            files.append(path)
    return files


def resolve_document_id(value: str) -> uuid.UUID:
    """Accept a document ID or a file path. A path is hashed the same way ingestion does it,
    so a document can be deleted after its file was moved or removed from disk."""
    try:
        return uuid.UUID(value)
    except ValueError:
        return document_id_for(str(Path(value).expanduser().resolve()))


def cmd_create_index(_: argparse.Namespace) -> int:
    print(ensure_index(get_settings()))
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    settings = get_settings()
    embedder = OpenAIEmbedder.from_settings(settings)
    vector_store = PineconeVectorStore.from_settings(settings)
    failures = 0
    with SessionLocal() as session:
        for path in _expand(args.paths):
            try:
                result = ingest_file(
                    path,
                    session=session,
                    embedder=embedder,
                    vector_store=vector_store,
                    settings=settings,
                )
                extra = (
                    f", {result.stale_vectors_deleted} stale vectors deleted"
                    if result.stale_vectors_deleted
                    else ""
                )
                print(f"{result.action:>9}  {result.chunk_count:>3} chunks  {path}{extra}")
            except Exception as exc:  # one bad file must not stop the rest
                failures += 1
                print(f"{'error':>9}  {path}: {type(exc).__name__}: {exc}", file=sys.stderr)
    return 1 if failures else 0


def cmd_list(_: argparse.Namespace) -> int:
    with SessionLocal() as session:
        rows = session.execute(
            select(Document, func.count(Chunk.id))
            .outerjoin(Chunk)
            .group_by(Document.id)
            .order_by(Document.source)
        ).all()
    for document, chunk_count in rows:
        print(f"{document.id}  {document.status:<8} {chunk_count:>3} chunks  {document.source}")
    if not rows:
        print("No documents ingested yet.")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        document = session.get(Document, uuid.UUID(args.document_id))
        if document is None:
            print(f"No document {args.document_id}", file=sys.stderr)
            return 1
        print(f"{document.source}  status={document.status}  hash={document.content_hash[:12]}…")
        for chunk in document.chunks:
            where = f"page {chunk.page}" if chunk.page else f"section {chunk.section!r}"
            print(f"\n--- {chunk.id}  ({chunk.token_count} tokens, {where})\n{chunk.text}")
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    settings = get_settings()
    embedder = OpenAIEmbedder.from_settings(settings)
    vector_store = PineconeVectorStore.from_settings(settings)
    with SessionLocal() as session:
        results = search(
            args.query,
            session=session,
            embedder=embedder,
            vector_store=vector_store,
            top_k=args.k or settings.retrieval_top_k,
        )
    if not results:
        print("No results.")
        return 0
    for rank, r in enumerate(results, start=1):
        where = f"page {r.page}" if r.page else (r.section or "")
        snippet = " ".join(r.text.split())[:160]
        print(f"{rank}. {r.score:.3f}  {display_source(r.source)} | {where}\n   {snippet}…")
    if args.context:
        context = build_context(results, max_tokens=settings.context_max_tokens)
        print(f"\n=== context ({context.token_count} tokens, {len(context.sources)} sources)")
        print(context.text)
    return 0


def cmd_delete(args: argparse.Namespace) -> int:
    settings = get_settings()
    vector_store = PineconeVectorStore.from_settings(settings)
    document_id = resolve_document_id(args.document)
    with SessionLocal() as session:
        result = delete_document(document_id, session=session, vector_store=vector_store)
    if result.found:
        print(f"Deleted {result.source} ({result.vectors_deleted} vectors)")
    else:
        print(
            f"No document {document_id} in Postgres; "
            f"cleaned up {result.vectors_deleted} orphan vector IDs"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="backend.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create-index", help="create the Pinecone index if missing")
    ingest = commands.add_parser("ingest", help="ingest files or folders")
    ingest.add_argument("paths", nargs="+")
    commands.add_parser("list", help="list ingested documents")
    show = commands.add_parser("show", help="show a document's chunks")
    show.add_argument("document_id")
    find = commands.add_parser("search", help="semantic search over ingested chunks")
    find.add_argument("query")
    find.add_argument("-k", type=int, default=None, help="number of results")
    find.add_argument("--context", action="store_true", help="also print the LLM context")
    remove = commands.add_parser("delete", help="delete a document from both stores")
    remove.add_argument("document", help="document ID or file path")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=get_settings().log_level, format="%(levelname)s %(name)s: %(message)s"
    )
    for noisy in ("httpx", "httpx2", "pinecone", "openai"):  # per-request logs drown out our own
        logging.getLogger(noisy).setLevel(logging.WARNING)
    handlers = {
        "create-index": cmd_create_index,
        "ingest": cmd_ingest,
        "list": cmd_list,
        "show": cmd_show,
        "search": cmd_search,
        "delete": cmd_delete,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
