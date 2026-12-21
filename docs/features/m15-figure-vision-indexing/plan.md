# Implementation Plan: PDF Figure Extraction & Cached Multimodal Vision Indexing

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/m15-figure-vision-indexing`

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| `db/` & `alembic/` | `src/chunk_me/db/models.py`, `alembic/versions/0007_document_figures.py` | `DocumentFigure` ORM model, relationship + `figure_count` property, `CASCADE` FK migration |
| `core/` & `schemas/` | `src/chunk_me/core/config.py`, `src/chunk_me/schemas/{chunking,documents,profiler,retrieval}.py` | Vision settings, `include_figures`, `FigureDraft`/`FigureSummary`, `RetrievedChunk.metadata_json` |
| `services/llm/` | `src/chunk_me/services/llm/{base,gemini,openrouter}.py` | `VisionResult`, `VisionLLMProvider`, `generate_from_image()` adapters |
| `services/` | `figure_extractor.py`, `vision_captioner.py`, `parser.py`, `indexing.py`, `analyzer/{analyzer,calibration}.py`, `retrieval/{sql,hydration,rerank_stage,service}.py` | Offline PDF figure extraction, DB/Redis cached Vision captioner, indexing & retrieval metadata |
| `agents/`, `lifespan`, `api/v1/`, `scripts/` | `agents/profiler.py`, `lifespan.py`, `api/v1/documents.py`, `scripts/seed_demo.py` | Profiler advisories/calibration, DI wiring, upload persistence, authenticated image endpoint |
| `frontend/src/` | `api/{types,client}.ts`, `utils/pipelineConfig.ts`, `left-pane/{StrategyForm,HitlApprovalCard,ProfilerCard,IndexList,strategy-form/PreprocessingFields}.tsx`, `right-pane/{FigurePreview,ChunksInspector}.tsx` | Toggle, `+figures` tag, Profiler stat, Bearer-fetched thumbnail & lightbox |
| `tests/` | `tests/unit/{test_figure_extractor,test_vision_captioner,test_figure_api,test_chunking_schemas,test_analyzer}.py`, `tests/integration/test_indexing_db.py` | Full unit and Postgres integration coverage |

## 2. Ordered Implementation Checklist
- [x] **1.** Create `DocumentFigure` ORM model, `Document.figures` relationship & `figure_count` property, and Alembic migration `0007_document_figures.py` (`src/chunk_me/db/models.py`, `alembic/versions/0007_document_figures.py`)
- [x] **2.** Add Vision settings to `Settings` with `get_model_spec` validation (`src/chunk_me/core/config.py`)
- [x] **3.** Add `include_figures: bool = False` (+ hash omission), `FigureDraft`/`FigureSummary`/`figure_count`, `DocumentFeatures.figure_count`/`figure_samples`, and `RetrievedChunk.metadata_json` (`src/chunk_me/schemas/{chunking,documents,profiler,retrieval}.py`)
- [x] **4.** Thread `metadata_json` through `services/retrieval/{sql,hydration,rerank_stage,service}.py` with backward-compatible defaults
- [x] **5.** Implement offline PDF figure extractor and wire into `_parse_pdf_sync` (`src/chunk_me/services/figure_extractor.py`, `src/chunk_me/services/parser.py`)
- [x] **6.** Add `VisionResult`/`VisionLLMProvider` and `generate_from_image()` on Gemini & OpenRouter providers (`src/chunk_me/services/llm/{base,gemini,openrouter}.py`)
- [x] **7.** Implement DB/Redis SHA-256 cached `VisionCaptioner` with `Semaphore`, budget tracking, Langfuse spans, and partial failure fallback (`src/chunk_me/services/vision_captioner.py`)
- [x] **8.** Wire `VisionCaptioner` and figure chunking into `IndexingService` and `lifespan.py` (`src/chunk_me/services/indexing.py`, `src/chunk_me/lifespan.py`)
- [x] **9.** Wire `figure_count`/`figure_samples` and `include_figures` calibration into `analyzer/{analyzer,calibration}.py` and `agents/profiler.py`
- [x] **10.** Persist `DocumentFigure` rows on upload, add `GET /api/v1/documents/{document_id}/figures/{figure_id}/image`, and support PDF figures in `scripts/seed_demo.py`
- [x] **11.** Update `frontend/src/api/{types,client}.ts`, `utils/pipelineConfig.ts`, `PreprocessingFields.tsx`, `StrategyForm.tsx`, `HitlApprovalCard.tsx`, `IndexList.tsx`, and `ProfilerCard.tsx`
- [x] **12.** Create `frontend/src/components/right-pane/FigurePreview.tsx` and integrate inline thumbnails + click-to-zoom lightbox into `ChunksInspector.tsx`
- [x] **13.** Add unit and integration tests (`test_figure_extractor.py`, `test_vision_captioner.py`, `test_figure_api.py`, `test_chunking_schemas.py`, `test_analyzer.py`, `test_indexing_db.py`)
- [x] **14.** Run `uv run alembic upgrade head`, all `AGENTS.md` quality gates, line-count audit (`<= 600L`), and commit on `feat/m15-figure-vision-indexing`

## 3. Verification Commands
- `uv run alembic upgrade head`
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run pytest`
- `cd frontend && npm run build`

## 4. Risks & Gotchas
- PyMuPDF 2.2 does not natively encode WebP via `Pixmap.tobytes`, so use native JPEG (`jpg_quality=78 -> 62 -> 48`, then `0.8x` downscaling) with zero Pillow dependency.
- Keep `Document.figure_count` backed by `(self.features or {}).get("figure_count") or 0` so `list_documents` never triggers lazy-loading on `Document.figures` or pulls binary `image_bytes`.
- `get_figure_image` must enforce `is_demo=True OR session_id == current_session.session_id` and never rely on cookies; frontend uses `fetch()` + `URL.createObjectURL(blob)` with `AbortController` + revoke cleanup.
- Do not edit `docs/DEV_LOG.md` or `docs/PLAN.md` during `start-issue`.
- Put new figure API unit tests in `tests/unit/test_figure_api.py` instead of growing deferred `tests/unit/test_documents_api.py`.
