# Feature Spec: PDF Figure Extraction & Cached Multimodal Vision Indexing

- **ID:** `m15`
- **Source:** [docs/plan/milestone-15-figure-vision-indexing.md](../../plan/milestone-15-figure-vision-indexing.md)
- **Branch:** `feat/m15-figure-vision-indexing`
- **Date:** 2026-12-21

## 1. Objective
Enable ChunkMe to answer questions trapped inside PDF diagrams, wiring schematics, pinout drawings, and architecture charts by extracting meaningful figures offline during upload (`$0` LLM cost), lazily generating structured multimodal Vision descriptions only when opted in (`include_figures=True`), caching captions by image SHA-256 in PostgreSQL and Redis, indexing figures natively alongside text chunks, and rendering authenticated click-to-zoom figure previews in `ChunksInspector`.

## 2. Scope & Non-Goals
- **In Scope:**
  - Offline PyMuPDF raster (`get_images`) + vector (`cluster_drawings`) extraction inside `asyncio.to_thread` with icon (`<120×120` pts), full-page fill (`>90%`), repeated logo (`>2` pages or duplicate SHA-256), and table overlap filtering.
  - Native JPEG thumbnail compression (`image/jpeg`, `<=600px` max edge, `<=40 KB` target per figure, capped at `12` figures/document) via PyMuPDF (`tobytes("jpg", jpg_quality=...)` — verified in `.venv`, zero Pillow dependency).
  - `document_figures` PostgreSQL table (`ON DELETE CASCADE` to `documents`) via Alembic migration `0007_document_figures`.
  - Opt-in `include_figures: bool = False` across all 4 `ChunkingConfig` variants (omitted from `compute_config_hash()` when `False`).
  - Server-configured Vision models in `Settings` (`vision_primary_model = "gemini-3.5-flash-lite"`, `vision_fallback_model = "openai/gpt-4.1-mini"`, `vision_concurrency = 2`, `vision_timeout_seconds = 25.0`, `vision_cache_ttl_seconds = 604800`).
  - `GeminiProvider.generate_from_image()` (`Part.from_bytes`) and `OpenRouterProvider.generate_from_image()` (base64 `image_url` data URI).
  - `VisionCaptioner` with DB reuse -> Redis `figure_caption:v1:{sha256}` cache -> `asyncio.Semaphore(2)` bounded multimodal calls -> `daily_budget` -> Langfuse `vision_figure_caption` spans -> partial-failure fallback to `nearby_caption`.
  - M14-style Profiler calibration: may recommend `include_figures=True` with a Vision quota warning when diagrams are detected, while `HitlApprovalCard`'s **Clean Baseline** button keeps `include_figures=False` and manual `StrategyForm` defaults to `False`.
  - Authenticated `GET /api/v1/documents/{document_id}/figures/{figure_id}/image` endpoint (`is_demo=True OR session_id == current_session.session_id`) and Bearer-fetched inline thumbnails + portal lightbox in `ChunksInspector`.
  - Carry `metadata_json` through `RetrievedChunk` and retrieval SQL/hydration/rerank helpers (backward-compatible default `{}`).
  - Fresh PDF figure persistence support in `scripts/seed_demo.py`.
- **Out of Scope / Non-Goals:**
  - Per-strategy Vision model dropdown in `StrategyForm`.
  - Backfill migration for pre-existing database document rows.
  - WebP encoding (PyMuPDF 2.2 lacks native WebP output; JPEG avoids adding Pillow).
  - Modifying `docs/DEV_LOG.md`, `docs/PLAN.md`, or deferred >600L modules (other than minimal type additions in `frontend/src/api/types.ts`).

## 3. Functional Requirements
1. **FR-1 (Offline Extraction):** `DocumentParser` extracts up to `12` deduplicated raster/vector figures from uploaded PDFs at `$0` LLM cost without failing upload if figure extraction throws an error.
2. **FR-2 (Canonical Config Hash):** `include_figures=False` is omitted from `compute_config_hash()` so all M1–M14 hashes stay identical; `include_figures=True` produces a distinct hash so `Strategy A vs B` (`Figures ON vs OFF`) runs cleanly.
3. **FR-3 (Lazy Cached Vision):** During `IndexingService.process_index` with `include_figures=True`, captions resolve in order: (1) DB `vision_description`, (2) Redis `figure_caption:v1:{image_sha256}`, (3) Gemini primary -> OpenRouter fallback. Completed captions are persisted immediately.
4. **FR-4 (Partial Failure Resilience):** Per-figure `429`, timeout, budget cap, or provider error logs a warning, leaves `vision_description=NULL` for future retry, falls back to `nearby_caption` text, and allows indexing to finish `ready`.
5. **FR-5 (Native Retrieval & Citations):** Figure chunks index as `chunk_level="standard"` with `section_path="Figure {figure_id}"`, formatted `[Figure {figure_id} | Page {page_number}]` content, and `metadata_json={"is_figure": True, "figure_id": ..., "figure_db_id": ..., "nearby_caption": ..., "vision_described": ...}`.
6. **FR-6 (Authenticated Previews):** `GET /api/v1/documents/{document_id}/figures/{figure_id}/image` enforces Bearer JWT + row-level isolation and returns `Cache-Control: private, max-age=3600`. Frontend fetches via `Authorization: Bearer` + `URL.createObjectURL(blob)` with abort and revoke cleanup.

## 4. Non-Functional & `AGENTS.md` Invariants
- **Baseline-First & Configurability:** Clean Baseline in `HitlApprovalCard` and default `StrategyForm` keep `include_figures=False`. All existing non-figure pipelines behave identically.
- **Async / Concurrency:** Extraction runs inside `asyncio.to_thread` within `_parse_pdf_sync`; Vision calls are bounded by `asyncio.Semaphore(settings.vision_concurrency)` with `asyncio.timeout` and `tenacity` retries.
- **Auth & Isolation:** Bearer JWT only; zero cookies; `is_demo=True OR session_id == current_session.session_id` on figure image endpoint; `ON DELETE CASCADE` handles session TTL cleanup.
- **Prompt & Rendering Safety:** `UNTRUSTED_CONTEXT_RULE` + `wrap_untrusted_context()` wrap filenames/captions in Vision prompts; frontend lightbox uses `createPortal(..., document.body)` with `Escape` dismissal.
- **Observability:** Langfuse `vision_figure_caption` generation spans with usage & USD cost and typed no-op fallback.
- **Stack Guardrails:** Zero new dependencies; no `litellm`, `torch`, `sentence-transformers`, Pillow, `EventSource`, cookie auth, or `os.environ`.

## 5. API, Schema & Database Contracts
- **Backend Schemas:** `src/chunk_me/schemas/{chunking,documents,profiler,retrieval}.py`.
- **Database / Alembic:** `DocumentFigure` model in `src/chunk_me/db/models.py`; migration `alembic/versions/0007_document_figures.py`.
- **API Endpoints:**
  - `POST /api/v1/documents/upload` persists extracted `DocumentFigure` rows and includes `figure_count` on `DocumentSummary` & `DocumentFeatures`.
  - `GET /api/v1/documents/{document_id}/figures/{figure_id}/image` returns raw `image/jpeg` bytes with private caching.
- **Frontend Types & UI:** `frontend/src/api/{types,client}.ts`, `utils/pipelineConfig.ts`, `StrategyForm`, `PreprocessingFields`, `HitlApprovalCard`, `ProfilerCard`, `IndexList`, `FigurePreview`, `ChunksInspector`.

## 6. Edge Cases & Failure Modes
- PDF with zero figures -> `include_figures` clamped to `False` in `get_or_create_index`, `calibration.py`, and disabled in `StrategyForm`.
- Corrupt vector drawing tree or `find_tables()` failure -> caught per page so extraction continues.
- Oversized figure crop (`>40 KB`) -> iterative JPEG quality step-down (`78 -> 62 -> 48`) then `0.8x` downscaling.
- Unauthenticated or cross-session figure image fetch -> `401` / `404`.
- Partial Vision `429`/budget cap mid-document -> completed captions stay saved in Redis + DB; remaining figures index with `nearby_caption` and `vision_described=False`.
- Component unmount / run switch mid-thumbnail fetch -> `AbortController.abort()` + `URL.revokeObjectURL()`.

## 7. Acceptance Criteria
- [x] Alembic migration `0007_document_figures` applies cleanly (`upgrade head`).
- [x] Raster/vector extraction, filtering, JPEG compression, captioning, and 12-figure cap tested in `test_figure_extractor.py`.
- [x] DB reuse, Redis SHA-256 cache, Gemini->OpenRouter fallback, and partial 429/budget fallback tested in `test_vision_captioner.py`.
- [x] Figure image endpoint auth/isolation/headers tested in `test_figure_api.py`.
- [x] `include_figures` config hash compatibility and Profiler calibration tested in `test_chunking_schemas.py` & `test_analyzer.py`.
- [x] Indexing with `include_figures=True`, retrieval `metadata_json`, and cascade delete tested in `test_indexing_db.py`.
- [x] All `AGENTS.md` quality gates (`ruff check`, `ruff format --check`, `mypy`, `pytest`, `frontend npm run build`) pass cleanly.
