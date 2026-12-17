# Implementation Plan: Spatial PDF Cleanup & Structured Key-Value Table Indexing

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/m14-spatial-pdf-tables`

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| `alembic/` & `db/` | `alembic/versions/0003_cleaned_document_text.py`, `src/chunk_me/db/models.py` | Nullable `cleaned_raw_text` & `cleaned_page_map` columns on `documents` + `has_cleaned_text` property |
| `schemas/` | `src/chunk_me/schemas/documents.py`, `chunking.py`, `profiler.py` | `ParseResult` / `DocumentSummary` cleanup fields, opt-in `ChunkingConfig` fields + backward-compatible `compute_config_hash`, `DocumentFeatures` metrics |
| `services/` | `src/chunk_me/services/pdf_spatial.py`, `table_compressor.py`, `parser.py`, `indexing.py`, `analyzer.py` | Pure-NumPy 10-page DBSCAN spatial redaction, dot-leader normalization, page-split KV table stitcher & row splitter, pre-chunking orchestration, structural stats & calibration |
| `agents/` | `src/chunk_me/agents/profiler.py` | `ProfilerState`, `start_profile` spatial metrics passthrough, prompt/LLM schema support |
| `api/v1/` | `src/chunk_me/api/v1/documents.py` | Persist `cleaned_raw_text` / `cleaned_page_map` and forward spatial stats on upload |
| `frontend/src/` | `frontend/src/api/types.ts`, `utils/pipelineConfig.ts`, `components/left-pane/StrategyForm.tsx`, `LeftPane.tsx`, `IndexList.tsx`, `ProfilerCard.tsx` | TypeScript schema parity, `+clean` / `+dotclean` / `+KV tables` tags, per-strategy toggles, profiler tooltips |
| `tests/` | `tests/unit/test_pdf_spatial.py`, `test_table_compressor.py`, `test_chunking_schemas.py`, `test_chunkers.py`, `test_analyzer.py`, `test_profiler_agent.py`, `tests/integration/test_indexing_db.py` | Unit & live PostgreSQL integration tests |

## 2. Ordered Implementation Checklist
- [x] **1.** Add Alembic migration `0003_cleaned_document_text.py` and update `Document` ORM (`src/chunk_me/db/models.py`).
- [x] **2.** Extend schemas in `src/chunk_me/schemas/documents.py`, `chunking.py`, and `profiler.py` (including `compute_config_hash`).
- [x] **3.** Implement `src/chunk_me/services/pdf_spatial.py` and integrate into `src/chunk_me/services/parser.py` and `src/chunk_me/api/v1/documents.py`.
- [x] **4.** Implement `src/chunk_me/services/table_compressor.py` (dot-leader normalization, page-split stitching, caption resolution, KV serialization, row-boundary splitting) and wire into `src/chunk_me/services/indexing.py`.
- [x] **5.** Update `src/chunk_me/services/analyzer.py` and `src/chunk_me/agents/profiler.py` for spatial/dot-leader feature extraction and deterministic M14 recommendations.
- [x] **6.** Update frontend types, tags, and UI components (`frontend/src/api/types.ts`, `utils/pipelineConfig.ts`, `StrategyForm.tsx`, `LeftPane.tsx`, `IndexList.tsx`, `ProfilerCard.tsx`).
- [x] **7.** Add unit and integration tests (`test_pdf_spatial.py`, `test_table_compressor.py`, schema/chunker/profiler/analyzer tests, and `test_indexing_db.py`).
- [x] **8.** Run `alembic upgrade head` and verify all quality gates (`ruff check .`, `ruff format --check .`, `mypy .`, `pytest`, `cd frontend && npm run build`).

## 3. Verification Commands
- `uv run alembic upgrade head`
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run pytest`
- `cd frontend && npm run build`

## 4. Risks & Gotchas
- Ensure `pymupdf4llm.to_markdown` operates cleanly on an in-memory redacted PyMuPDF `Document` (verified directly on PyMuPDF 1.25+ in unit tests).
- Keep all new fields on `extra="forbid"` Pydantic models defaulted so pre-M14 DB JSONB rows remain valid.
- Existing analyzer/profiler tests with dense-table fixtures may trigger auto `table_format="key_value"`; review and align any fixture assertions cleanly.
