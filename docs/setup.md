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

## Commands
```bash
uv sync                                   # create .venv and install locked dependencies
cp .env.example .env                      # then fill in keys as milestones need them
uv run uvicorn backend.api.main:app --reload   # start API on http://127.0.0.1:8000
curl http://127.0.0.1:8000/health          # -> {"status":"ok",...}
uv run pytest                             # tests
uv run ruff check . && uv run ruff format --check .   # lint + format check
```
API docs (OpenAPI) are served at http://127.0.0.1:8000/docs.
