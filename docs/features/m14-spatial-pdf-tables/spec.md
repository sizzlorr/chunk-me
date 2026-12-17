# Feature Spec: Spatial PDF Cleanup & Structured Key-Value Table Indexing

- **ID:** `m14`
- **Source:** [docs/plan/milestone-14-spatial-pdf-tables.md](../../plan/milestone-14-spatial-pdf-tables.md)
- **Branch:** `feat/m14-spatial-pdf-tables`
- **Date:** 2026-12-17

## 1. Objective
Eliminate repeating running header/footer noise, dot-leader punctuation bloat (`. . . . .`), and cross-page Markdown table splits in technical datasheets and statistical PDFs via zero-LLM-cost, strictly opt-in preprocessing and structured Key-Value table indexing—making every optimization independently A/B testable in Arena `Strategy A vs B` and the Batch Evaluation Runner.

## 2. Scope & Non-Goals
- **In Scope:**
  - Spatial 10-page sliding-window pure-NumPy DBSCAN header/footer detection and PyMuPDF in-memory redaction at PDF upload time, persisting nullable `cleaned_raw_text` and `cleaned_page_map` alongside raw `raw_text` and `page_map`.
  - Opt-in per-strategy flags (`strip_headers_footers`, `normalize_dot_leaders`, `table_format`) across all 4 `ChunkingConfig` variants (`recursive`, `parent_child`, `semantic`, `markdown`) with backward-compatible `compute_config_hash`.
  - Pre-chunking dot-leader normalization (`. . . . .` -> ` | ` outside fenced code blocks), cross-page Markdown pipe-table stitching, caption/section header resolution, row-wise Key-Value serialization (`Table: <caption_or_section>\n- Col: Val`), row-boundary splitting, and `chunks.metadata_json["raw_table_markdown"]` retention.
  - Analyzer & Profiler Agent (`DocumentStructureAnalyzer`, `calibrate_recommendation`, `ProfilerAgent`) auto-detection and recommendation of M14 flags.
  - Frontend schema parity, per-strategy checkboxes in `StrategyForm.tsx`, compact `+clean` / `+dotclean` / `+KV tables` pills in `IndexList.tsx`, `PipelineConfigDrawer.tsx`, and `ArenaControls.tsx`, and cleanup stats tooltips in `ProfilerCard.tsx`.
- **Out of Scope / Non-Goals:**
  - OCR on scanned/image-only PDFs.
  - Adding `scikit-learn`, `torch`, `sentence-transformers`, `litellm`, or S3/MinIO storage.
  - Automatic re-parsing of already-uploaded PDFs for `cleaned_raw_text` (`normalize_dot_leaders` and `table_format="key_value"` work immediately on existing stored `raw_text`).

## 3. Functional Requirements
1. **FR-1 (Spatial Header/Footer Cleanup):** At PDF parse time, extract margin blocks (`y0/H <= 0.12` or `y1/H >= 0.88`), run sliding 10-page window (`stride=5`) pure-NumPy DBSCAN (`eps=0.045`, `min_samples=4` distinct pages) with safety guards for body paragraphs (`len > 160`), tall blocks (`> 40%` page height), numbered headings, and tables. When `>= 1` block matches, redact in memory and re-extract `cleaned_raw_text` / `cleaned_page_map`; leave header-free PDFs and non-PDFs with `None`.
2. **FR-2 (Dual Text & Canonical Hashing):** Store `cleaned_raw_text` and `cleaned_page_map` on `documents`, expose `has_cleaned_text` on `DocumentSummary`, and omit default M14 values (`strip_headers_footers=False`, `normalize_dot_leaders=False`, `table_format="markdown"`) from `compute_config_hash`.
3. **FR-3 (Dot-Leader Normalization):** When `normalize_dot_leaders=True`, collapse runs of `>= 4` dots or spaced dots (`(?:\.\s*){4,}`) into `" | "` outside fenced code blocks while preserving ellipses (`...`), decimals, and version numbers, and remapping `PageSpan` offsets.
4. **FR-4 (Key-Value Table Compression & Row-Boundary Splitting):** When `table_format="key_value"`, stitch page-split pipe tables with matching column counts (stripping duplicated header/separator rows), resolve caption or ATX section header, serialize rows as `Table: <caption_or_section>\n- Col: Val`, split oversized tables strictly on row boundaries repeating `Table: ...`, and store original Markdown in `chunks.metadata_json["raw_table_markdown"]`.
5. **FR-5 (Profiler & UI Controls):** Surface `header_footer_blocks_stripped`, `header_footer_samples`, `dot_leader_line_count`, and `dot_leader_char_ratio` on `DocumentFeatures`; auto-enable opt-in M14 flags in `calibrate_recommendation` when thresholds trigger; expose per-strategy toggles and tags in the React SPA.

## 4. Non-Functional & `AGENTS.md` Invariants
- **Baseline-First & Configurability:** Clean Baseline documents keep `strip_headers_footers=False`, `normalize_dot_leaders=False`, and `table_format="markdown"` with unchanged `config_hash` values.
- **Async / Concurrency:** Spatial DBSCAN and PyMuPDF redaction execute inside `_parse_pdf_sync` via `asyncio.to_thread(...)` bounded by `pdf_parse_timeout_seconds`.
- **Auth & Isolation:** All endpoints preserve Bearer JWT auth and `is_demo=True OR session_id == current_session.session_id` scoping; demo documents remain immutable.
- **Observability:** Existing Langfuse spans and `ProfilerState` checkpoints remain intact; new `DocumentFeatures` fields default safely under `extra="forbid"`.
- **Stack Guardrails:** Zero new packages; uses `numpy>=2.1`, `pymupdf>=1.25`, `pymupdf4llm`, SQLAlchemy 2.0 async, Alembic, Pydantic v2, and strict TypeScript.

## 5. API, Schema & Database Contracts
- **Backend Schemas:** `ParseResult` & `DocumentSummary` (`src/chunk_me/schemas/documents.py`), `RecursiveConfig` / `ParentChildConfig` / `SemanticConfig` / `MarkdownConfig` & `compute_config_hash` (`src/chunk_me/schemas/chunking.py`), `DocumentFeatures` (`src/chunk_me/schemas/profiler.py`).
- **API Endpoints:** `POST /api/v1/documents/upload` persists `cleaned_raw_text` / `cleaned_page_map` and passes spatial metrics to `ProfilerAgent`; `GET /api/v1/documents` & `GET /api/v1/documents/{id}` expose `has_cleaned_text`.
- **Database / Alembic:** Migration `0003_cleaned_document_text` adds nullable `cleaned_raw_text (TEXT)` and `cleaned_page_map (JSONB)` on `documents` (`src/chunk_me/db/models.py`).
- **Frontend Types & UI:** Strict parity in `frontend/src/api/types.ts`, tags in `frontend/src/utils/pipelineConfig.ts`, toggles in `StrategyForm.tsx`, wired through `LeftPane.tsx` & `IndexList.tsx`, and tooltips in `ProfilerCard.tsx`.

## 6. Edge Cases & Failure Modes
- PDFs with `< 4` pages or no repeating margin blocks return `cleaned_raw_text = None` (`has_cleaned_text = False`) with disabled checkbox in UI.
- Unexpected errors during optional spatial redaction degrade gracefully to `cleaned_raw_text = None` without failing PDF upload.
- Fenced code blocks (` ``` ` / `~~~`), standard `...` ellipses, decimals (`4.0`), and version numbers (`1.2.3.4`) are preserved during dot-leader normalization.
- Single ultra-wide table rows exceeding `max_tokens` emit 1 row per chunk so splitting always makes progress.

## 7. Acceptance Criteria
- [x] Alembic migration `0003_cleaned_document_text` applies cleanly (`upgrade` and `downgrade`).
- [x] Spatial DBSCAN strips repeating headers/footers across sliding 10-page windows (including chapter shifts) while respecting paragraph/heading/table safety guards.
- [x] `normalize_dot_leaders` and `table_format="key_value"` transform stored text accurately at index time across all 4 chunking strategies and preserve `raw_table_markdown`.
- [x] `compute_config_hash` preserves backward compatibility for default configs and diverges when any M14 flag is enabled.
- [x] `ruff check .`, `ruff format --check .`, `mypy .`, `pytest`, and `cd frontend && npm run build` pass with zero errors.
