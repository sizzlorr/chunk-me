# Implementation Plan: PDF Figure Extraction RAG Quality Fix & Reliability / UX / CI Hardening

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/m26-figure-quality-and-hardening`

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| `services/` | `src/chunk_me/services/figure_captions.py` *(new)*, `src/chunk_me/services/figure_extractor.py` | Split caption stitching helpers; add uncaptioned text-box vector filter and caption-aware artwork deduplication |
| `services/` | `src/chunk_me/services/vision_captioner.py`, `src/chunk_me/services/indexing.py` | Batch in-**Document** `image_sha256` Vision caption reuse at `$0` extra Vision cost (even without Redis) |
| `bench/` | `src/chunk_me/bench/sse.py`, `src/chunk_me/bench/client.py` | Require `done_received` on SSE completion; retry premature clean EOF |
| `services/arena/` | `src/chunk_me/services/arena/service.py`, `src/chunk_me/services/arena/streaming.py` | Close active trace exactly once on `asyncio.CancelledError` during pre-coordinator retrieval and unstarted coordinator/retry task cancellation via `make_end_trace_once()` |
| `frontend/src/` | `App.tsx`, `components/results/ResultsReportPage.tsx`, `components/results/useResultsReportLoader.ts`, `components/results/ReportHeaderActions.tsx`, `components/center-pane/SaveBenchmarkReportModal.tsx`, `components/center-pane/ArenaControls.tsx`, `components/center-pane/RunConfigModal.tsx`, `utils/pipelineConfig.ts` | Malformed slug decoding guard, error alert wrapping, async unmount/race guards, `390x844` filename wrapping, empty pill hiding, portal modal mount, `Clean Baseline` / `Custom Prompt` / `Customized` pill clarity, and `use_custom_instructions` row gating |
| `tests/` & CI | `tests/conftest.py`, `tests/unit/test_figure_extractor.py`, `tests/unit/test_vision_captioner.py`, `tests/unit/test_bench_sse.py`, `tests/unit/test_arena_tracing_spans.py`, `tests/unit/test_db_optimization.py`, `tests/integration/test_figures_db.py`, `.github/workflows/ci.yml` | No-op `SpyObservability(enabled=False)`, real `VisionCaptioner` in `test_db_optimization.py`, seam tests for Track A & B, `npm run lint:boundaries` and Alembic round-trip in CI |

## 2. Test Seams
| Public Seam | What It Catches | What It Misses | External-Only Mocks |
| :--- | :--- | :--- | :--- |
| `extract_pdf_figures(doc)` (`figure_extractor.py`) | Uncaptioned dense code/fill box rejection, captioned & sparse vector preservation, distinct reused-artwork retention, 3+-page logo drop, `figure_captions.py` split parity | Unseen external PDF rendering quirks | None (in-memory PyMuPDF PDFs) |
| `VisionCaptioner.caption_document_figures()` & `IndexingService.index_document()` | In-**Document** `image_sha256` caption reuse with `redis_client=None` (`1` LLM call for 2 identical figures, `0` when sibling has DB description) | Live Gemini/OpenRouter latency | `VisionLLMProvider` |
| `SseRunAccumulator` / `RagBenchClient.stream_arena_run()` | Premature clean SSE EOF rejected and retried until `event: done` | Real proxy network behavior | Mock `httpx` SSE transport |
| `ArenaService.stream_run()` & `SpyObservability(enabled=False)` | `trace.end()` invoked on retrieval `asyncio.CancelledError`; disabled spy returns no-op `TraceHandle` | Live Langfuse OTel export | Fake retrieval/provider/spy |
| CI Alembic round-trip + Frontend build/lint | Broken `downgrade()` across `0001`–`0009`; import boundary or TS strict errors | Browser layout regression until M21 | None |

## 3. Ordered Implementation Checklist
- [x] **1.** Extract caption helpers into `src/chunk_me/services/figure_captions.py` and wire into `src/chunk_me/services/figure_extractor.py`
- [x] **2.** Implement uncaptioned vector text-box filter and caption-aware artwork deduplication in `src/chunk_me/services/figure_extractor.py`
- [x] **3.** Add `FigureCaptionInput` & `VisionCaptioner.caption_document_figures()` in `src/chunk_me/services/vision_captioner.py` and delegate from `IndexingService._build_figure_drafts()` (`src/chunk_me/services/indexing.py`)
- [x] **4.** Add `done_received` check in `src/chunk_me/bench/sse.py` and clean-EOF retry in `src/chunk_me/bench/client.py`
- [x] **5.** Ensure `trace.end()` runs on `asyncio.CancelledError` during pre-coordinator retrieval in `src/chunk_me/services/arena/service.py`
- [x] **6.** Apply frontend fixes (`App.tsx`, `useResultsReportLoader.ts`, `ReportHeaderActions.tsx`, `SaveBenchmarkReportModal.tsx`, `pipelineConfig.ts`, `ArenaControls.tsx`, `RunConfigModal.tsx`)
- [x] **7.** Align `SpyObservability.start_trace()` when `enabled=False` (`tests/conftest.py`) and update `.github/workflows/ci.yml` (`alembic` round-trip + `npm run lint:boundaries`)
- [x] **8.** Add unit & integration tests across `test_figure_extractor.py`, `test_vision_captioner.py`, `test_figures_db.py`, `test_bench_sse.py`, and `test_arena_tracing_spans.py`
- [x] **9.** Run full quality gates (`ruff check`, `ruff format --check`, `mypy`, `pytest`, `npm run lint:boundaries`, `npm run build`) and check module line counts

## 4. Verification Commands
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run pytest`
- `cd frontend && npm run lint:boundaries && npm run build`

## 5. Risks & Gotchas
- **Zero-text vector boxes in existing unit test:** `test_extract_pdf_figures_caps_and_prefers_captioned_figures` creates uncaptioned solid-filled rects with no text; FR-2 must only reject when dense extracted text overlaps the box.
- **`bench/client.py` pre-existing length (616L):** Keep the clean-EOF retry edit minimal and clean without bloating it further.
- **`SpyObservability(enabled=False)`:** Verify no existing test expects traces to be recorded when `enabled=False`.
