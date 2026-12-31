# Local setup (native, no Docker)

## Prerequisites
- [uv](https://docs.astral.sh/uv/) — installs Python 3.12 automatically from `.python-version`.
  Install: `curl -LsSf https://astral.sh/uv/install.sh | sh` (or `pip install --user uv`).
- PostgreSQL — needed from M1. On macOS, [Postgres.app](https://postgresapp.com/) is the simplest option.

## Database (one-time)
```bash
createdb research_platform          # app database
createdb research_platform_test     # used by the test suite (migrated and rolled back automatically)
uv run alembic upgrade head         # create/upgrade tables in the app database
```

## Ingestion (needs OPENAI_API_KEY and PINECONE_API_KEY in .env)
```bash
uv run python -m backend.cli create-index          # one-time; safe to re-run
uv run python -m backend.cli ingest tests/fixtures # files or folders (.md, .txt, .pdf)
uv run python -m backend.cli list                  # documents, status, chunk counts
uv run python -m backend.cli show <document_id>    # a document's stored chunks
uv run python -m backend.cli ingest evals/corpus/fastapi   # evaluation corpus (22 FastAPI docs pages)
uv run python -m backend.cli search "question" [-k 5] [--context]
uv run python -m backend.cli delete <id | path>    # remove from Pinecone + Postgres (path works even if the file is gone)
```

## Commands
```bash
uv sync                                   # create .venv and install locked dependencies
cp .env.example .env                      # then fill in keys as milestones need them
uv run uvicorn backend.api.main:app --reload   # start API on http://127.0.0.1:8000
curl http://127.0.0.1:8000/health          # -> {"status":"ok",...}
uv run pytest                             # tests (paid/external API tests skipped)
uv run pytest -m integration              # real OpenAI + Pinecone calls (fractions of a cent)
uv run ruff check . && uv run ruff format --check .   # lint + format check
```
API docs (OpenAPI) are served at http://127.0.0.1:8000/docs.
