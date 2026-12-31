# Architecture decisions

Format: context → alternatives → decision → consequences → revisit when.

## D1 — PostgreSQL is the source of truth for documents and chunks (M0, agreed)
- **Context:** Chunks live in two stores: Postgres (records) and Pinecone (vectors).
- **Alternatives:** Pinecone holds text + metadata as the only store.
- **Decision:** Postgres stores canonical document and chunk records (text, source, page/section, content hash, stable chunk ID). Pinecone stores vectors keyed by the same chunk ID plus only the metadata needed for filtering.
- **Consequences:** The vector index can be rebuilt from Postgres, e.g. after an embedding-model change. Citation IDs are validated against Postgres. Cost: two stores to keep consistent, so M1 must test partial failures and deletion across both.
- **Revisit when:** never likely; possibly if pgvector replaces Pinecone, which would collapse the two stores into one.

## D2 — Providers: OpenAI embeddings; Claude or OpenAI for generation (M0, tentative)
- **Context:** The embedding model fixes the Pinecone index dimension and metric; changing it means re-embedding everything. Anthropic does not offer an embedding model.
- **Alternatives:** local sentence-transformers model (free, adds PyTorch, lower quality); Pinecone integrated inference (least code, but hides the vectors and couples us to Pinecone).
- **Decision:** OpenAI hosted embeddings (model, dimension and price to be verified against official docs at the start of M1). Generation via Claude or OpenAI through one small module; choose the default in M2. Pinecone serverless, free Starter tier, cosine metric.
- **Consequences:** Small per-call cost and network dependency; unit tests must mock providers.
- **Budget:** $5/month across providers (set by the user on 2026-12-12; set as a hard limit in each billing dashboard). Will be raised as needed.
- **Revisit when:** evaluation (M3/M8) shows retrieval quality is limited by the embedding model, or costs exceed budget.

## D3 — Tooling: uv + lockfile, Ruff, pytest, Python 3.12 (M0)
- **Decision:** `uv` manages the interpreter (`.python-version`) and dependencies (`uv.lock`); CI runs `uv sync --locked` so a stale lockfile fails the build. The project is not installed as a package (no build backend); pytest uses `pythonpath = ["."]`.
- **Consequences:** Reproducible installs. `importlib.metadata` cannot read the project's version, which is why `/health` reports the environment instead.
- **Revisit when:** we need to distribute the backend as a package or need a CLI entry point.

## D4 — Configuration via pydantic-settings (M0)
- **Decision:** One typed `Settings` class (`backend/config.py`) reads environment variables and `.env`. API keys are `SecretStr | None`, optional until a milestone needs them.
- **Consequences:** Typos in variable values fail at startup, but a missing key is only noticed when it is used. Revisit: validate required keys at startup once features depend on them.

## D5 — Persistence access: SQLAlchemy 2.0 + Alembic migrations (planned for M1)
- **Alternative:** raw `psycopg` with hand-written SQL files.
- **Decision:** Versioned Alembic migrations. Tables are created in M1, not M0.

## D6 — Document identity is the file path (M1, agreed)
- **Context:** Re-ingestion must not create duplicates, so we need to know when two files are "the same document".
- **Alternatives:** content-based identity (an edited file becomes a new document, and old versions stay searchable until deleted).
- **Decision:** `document_id = uuid5(namespace, absolute_path)`. The content hash (SHA-256 of the bytes) only detects changes: same path with a new hash means replace the document's chunks.
- **Consequences:** Deterministic IDs, so Postgres and Pinecone agree without a lookup. Moving or renaming a file makes it a new document, and the old one must be deleted explicitly. Identical files at two paths are stored twice.
- **Revisit when:** documents come from uploads or URLs rather than local paths (M6/M7), at which point identity becomes (user, upload name) or similar.

## D7 — Structure-aware chunking (M1, agreed; implemented in interval 2)
- **Decision:** Split on headings and paragraphs first (then sentences, then raw tokens as a last resort), and pack the pieces into chunks of up to 450 tokens (cl100k_base). Each new chunk starts with up to 50 tokens of whole sentences from the previous one. Chunks never cross a section or page boundary. A final leftover under 50 tokens is merged into the previous chunk, which may then exceed the maximum by up to 50 tokens. All values are configurable.
- **Alternative:** fixed token windows (simpler, but they cut mid-sentence and mix sections).
- **Revisit when:** M3 measurements compare chunk sizes and strategies.

## D8 — Ingestion status + retry semantics (M1)
- **Decision:** `documents.status` is one of pending, indexed or failed. A file is skipped only if its hash matches **and** its status is `indexed`. Same hash but not indexed means retry.
- **Why:** otherwise a run that crashed after writing Postgres but before finishing Pinecone would be skipped forever.

## D9 — Chunks are prefixed with their section heading (M1)
- **Context:** A chunk from the middle of a section ("They last about 10 years...") loses its topic.
- **Decision:** Every chunk of a Markdown section starts with `<heading>\n\n`. The parser therefore does not keep the heading line in the section text, which avoids duplicating it. The heading is also stored in `chunks.section`.
- **Consequences:** Better retrieval for chunks that rely on context, at a cost of a few tokens per chunk. Stored chunk text is no longer a verbatim slice of the source. Only the nearest heading is used, not the full path (H1 > H2 > H3).
- **Revisit when:** evaluation (M3) shows the full heading path would help.

## D10 — Write order and stale-vector cleanup (M1, agreed)
- **Context:** One ingestion run writes to two stores that cannot share a transaction. An edited document can shrink (10 chunks become 7), leaving stale vectors behind.
- **Decision (write order):** parse, chunk and embed first, with nothing written. Then one Postgres transaction (document `pending`, chunks replaced). Then Pinecone upsert and stale cleanup. Then `indexed`. Any Pinecone failure marks the document `failed` and re-raises, and the next run retries (D8).
- **Decision (stale cleanup):** after upserting, list Pinecone IDs with the prefix `<document_id>:` and delete those not in the new chunk set.
- **Alternatives:** write Postgres before embedding (a failed embed leaves the document half-updated); read old IDs from Postgres before replacing them (a crash after the commit loses track, leaving orphan vectors forever); delete all vectors then upsert (the document can't be searched during the update, or at all if the upsert fails).
- **Consequences:** Crash-safe and self-healing on retry, at the cost of one extra list call per update. Between the Postgres commit and the Pinecone upsert there is a short window where a vector's text in Postgres is already the new version; vector metadata carries `content_hash` so retrieval (M2) can detect and drop such mismatches. Listing is eventually consistent, but that's harmless here: we only delete IDs that are *not* in the new set.
- **Revisit when:** documents get very large (listing thousands of IDs per update), or ingestion becomes concurrent (two runs on the same document would need a lock).

## D11 — Deletion order and ID set (M1)
- **Decision:** Delete Pinecone vectors first, then the Postgres document (chunks cascade). The IDs to delete are the **union** of Postgres chunk IDs and Pinecone IDs listed by the `<document_id>:` prefix. Delete accepts a document ID or a path (hashed like ingestion), so it works after the file is gone from disk.
- **Why this order:** if the Pinecone call fails, Postgres still records the document and its chunk IDs, so re-running delete finishes the job. The reverse order would leave orphan vectors with no record pointing at them.
- **Why the union:** `list()` is eventually consistent and can miss vectors written seconds ago, and Postgres can miss vectors orphaned by an earlier crash. Deleting a missing ID is a no-op, so over-deleting is harmless.
- **Consequences:** Delete is idempotent: re-running it on a deleted or unknown document is safe and also cleans up orphans. While a delete is partway done (vectors gone, rows still there), the document is temporarily missing from search but remains listed.
- **Not done (possible later):** automatically pruning documents whose files were removed from disk during `ingest <folder>`; there is no soft-delete or undo.

## D12 — M2 providers and evaluation corpus (M2, agreed)
- **Generation:** OpenAI (one provider, key and budget shared with embeddings). The exact model will be checked against current docs in M2 part 2. Generation stays in one small module, so the provider can be swapped.
- **Corpus:** 22 pages of the FastAPI tutorial docs (MIT), pinned to commit `0a3e1fb`, committed under `evals/corpus/fastapi/` with LICENSE and ATTRIBUTION. Chosen because it's Markdown (exercises heading-aware chunking) and full of exact identifiers (`Depends`, `HTTPException`), which makes the M3 lexical-vs-semantic comparison meaningful.
- **Consequences:** Code examples are include directives in the originals, so the corpus is prose only. The parser now strips `{ #anchor }` heading attributes.

## D13 — Retrieval and context building (M2 part 1)
- **Retrieval:** embed the query with the same model; Pinecone top-k (default 5) with an optional `document_id $in` filter; load text from Postgres; drop orphan vectors and vectors whose metadata `content_hash` differs from Postgres (closes the D10 window).
- **Context:** label chunks S1..Sn in rank order; add while they fit a 3,000-token budget, skipping (not truncating) chunks that don't fit; wrap each in `<source>` tags and neutralise tag-like text inside chunks (basic prompt-injection hygiene).
- **Known limitation:** dropped matches reduce the result count below k (no over-fetch yet).
- **Observation:** an unanswerable question ("deploy to Kubernetes") scored 0.672, higher than answerable ones (0.47–0.66), so a raw similarity threshold is not a reliable abstention signal on its own. This is input to the part 2 design.
