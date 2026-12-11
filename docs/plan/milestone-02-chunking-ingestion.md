← [Master Plan](../PLAN.md) · [Prev: M1](milestone-01-foundation.md) · [Next: M3](milestone-03-hybrid-retrieval.md)

# Milestone 2: Polymorphic Chunking Engine, DB Schema & Async Ingestion Pipeline (Backend Only)

### Goal & Scope
Build the core data model, Alembic migrations, Pydantic v2 polymorphic chunking configurations, all 4 chunking splitters, document parser (PDF/MD/TXT), batched Gemini embedding service with Redis caching, and asynchronous background indexing pipeline.

### Dependencies (`uv add`)
- `pymupdf>=1.25` & `pymupdf4llm>=0.0.17` (digital PDF extraction & markdown structure preservation)
- `tiktoken>=0.8` (deterministic token counting across chunkers)
- `google-genai>=1.0` (Gemini `gemini-embedding-001` at 768 dims via `output_dimensionality=768`)
- `tenacity>=9.0` (exponential backoff retries for embedding API transient errors)
- `numpy>=2.1` (cosine distance breakpoint computation in `semantic` chunker)

### File Tree
```text
chunk_me/
├── alembic.ini
├── alembic/
│   ├── env.py                       # Async Alembic runner using Settings.database_url
│   └── versions/
│       └── 0001_initial_schema.py   # pgvector extension, documents, document_indexes, chunks, indexes
├── src/chunk_me/
│   ├── db/
│   │   ├── __init__.py
│   │   ├── base.py                  # DeclarativeBase + TimestampMixin
│   │   └── models.py                # Document, DocumentIndex, Chunk, ArenaRun (or ArenaRun in M5)
│   ├── schemas/
│   │   ├── chunking.py              # Discriminated Union ChunkingConfig + canonical_hash()
│   │   └── documents.py             # DocumentSummary, IndexJobStatus, ParseResult
│   └── services/
│       ├── parser.py                # DocumentParser (PDF via pymupdf4llm, MD, TXT; <=10MB)
│       ├── embeddings.py            # GeminiEmbeddingService (Semaphore, batching, Redis cache)
│       ├── chunkers/
│       │   ├── __init__.py
│       │   ├── base.py              # Chunker Protocol + ChunkDraft dataclass
│       │   ├── factory.py           # Strategy registry dispatching ChunkingConfig -> Chunker
│       │   ├── recursive.py         # RecursiveCharacterChunker
│       │   ├── parent_child.py      # ParentChildChunker (produces parent + linked child drafts)
│       │   ├── semantic.py          # SemanticChunker (sentence split + embedding breakpoint percentile)
│       │   └── markdown.py          # MarkdownHeaderChunker (header hierarchy + max_chunk_size cap)
│       └── indexing.py              # Async background indexer + idempotent (document_id, config_hash)
└── tests/
    ├── unit/
    │   ├── test_chunking_schemas.py # Discriminated Union validation, overlap < size, deterministic hash
    │   ├── test_chunkers.py         # All 4 splitters including parent_child links & semantic breakpoints
    │   ├── test_parser.py           # PDF/MD/TXT parsing, size limit, empty/corrupt file errors
    │   └── test_embeddings.py       # Batching, Redis cache hit/miss, Semaphore concurrency bound
    └── integration/
        └── test_indexing_db.py      # Real Postgres + pgvector persistence & partial HNSW verification
```

### Core Components & Contracts
1. **`ChunkingConfig` Discriminated Union (`schemas/chunking.py`)**:
   - `RecursiveConfig(strategy="recursive", chunk_size=512, chunk_overlap=64, separators=["\n\n", "\n", ". ", " ", ""])` (model validator: `0 <= chunk_overlap < chunk_size`).
   - `ParentChildConfig(strategy="parent_child", parent_chunk_size=1200, child_chunk_size=256, child_overlap=32)` (`child_overlap < child_chunk_size < parent_chunk_size`).
   - `SemanticConfig(strategy="semantic", breakpoint_threshold=0.75, min_chunk_size=128)` (`0.1 <= breakpoint_threshold <= 0.99`).
   - `MarkdownConfig(strategy="markdown", headers_to_split_on=["#", "##", "###"], max_chunk_size=800, strip_headers=False)`.
   - `ChunkingConfig = Annotated[RecursiveConfig | ParentChildConfig | SemanticConfig | MarkdownConfig, Field(discriminator="strategy")]`.
   - `compute_config_hash(config: ChunkingConfig) -> str`: `sha256` over canonical sorted JSON (`model_dump_json` / `json.dumps(sort_keys=True)`).
2. **`DocumentParser` (`services/parser.py`)**:
   - Validates extension (`.pdf`, `.md`, `.txt`) and size (`<= 10 MB`).
   - Offloads `pymupdf` / `pymupdf4llm` extraction to `asyncio.to_thread`; produces normalized text, `page_map` (start/end char offsets per page for PDFs so chunks retain `page_number`), and file `sha256`. Rejects scanned/image-only PDFs with a clear `422` message explaining OCR is out of scope.
3. **`GeminiEmbeddingService` (`services/embeddings.py`)**:
   - Calls `google-genai` `models.embed_content` with `model="gemini-embedding-001"`, `output_dimensionality=768`, and `task_type="RETRIEVAL_DOCUMENT"` (indexing) or `"RETRIEVAL_QUERY"` (search).
   - Computes cache key `emb:v1:gemini-embedding-001:768:{task_type}:{sha256(text)}`; fetches hits in one `MGET`, embeds only cache misses in batches (e.g. 64 texts/batch) bounded by `asyncio.Semaphore(settings.embedding_concurrency)` with `tenacity` backoff, and writes back with `MSET` + TTL.
4. **Indexing Pipeline (`services/indexing.py`)**:
   - Idempotent on `(document_id, config_hash)`: if an index is already `ready`, returns it immediately without re-embedding.
   - For `parent_child`, inserts parent chunks (`chunk_level="parent"`, `embedding=None`) first, flushes to get UUIDs, then embeds only child chunks (`chunk_level="child"`, `parent_chunk_id=...`).
   - Updates `DocumentIndex.embedded_chunks` incrementally so UI progress polling works smoothly in Milestone 4.

### Verification Steps & Definition of Done
1. `uv run alembic upgrade head` succeeds cleanly against local Docker Postgres+pgvector.
2. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .` -> 0 errors.
3. `uv run pytest` -> unit tests for all 4 chunkers, parser, embedding cache/semaphore, and DB integration test pass.
4. Append Milestone 2 entry to `DEV_LOG.md`.
