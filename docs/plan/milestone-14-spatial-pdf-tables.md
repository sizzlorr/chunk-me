← [Master Plan](../PLAN.md) · [Prev: M13](milestone-13-profiler-calibration-hardening.md) · [Next: M15](milestone-15-figure-vision-indexing.md)

# Milestone 14: Spatial PDF Cleanup & Structured Key-Value Table Indexing

### Goal & Scope
Implement two zero-LLM-cost, user-configurable PDF preprocessing & table indexing capabilities inspired by **PIER-QA (arXiv:2506.18027)** so technical manuals, datasheets, and pinout tables retrieve cleanly without running-header noise or split-table context loss, while keeping every setting toggleable for head-to-head A/B testing in **Arena `Strategy A vs B`** and the **Batch Evaluation Runner**:

1. **Spatial Header & Footer Removal (`strip_headers_footers: bool = False`)**:
   - Extract spatial `(x, y)` text block coordinates at PDF upload time and run a pure-NumPy 2D DBSCAN across sliding **10-page windows** in the top/bottom page margin bands (`y < 0.12` / `y > 0.88`), redacting repeating headers/footers in memory before `pymupdf4llm.to_markdown()`.
   - Persist both the original (`raw_text`, `page_map`) and cleaned (`cleaned_raw_text`, `cleaned_page_map`) Markdown on `documents` so users and the Profiler Agent can toggle **`Strip Headers & Footers`** per strategy at index time without ever re-uploading the PDF.
2. **Structured Key-Value Table Compression (`table_format: Literal["markdown", "key_value"] = "markdown"`)**:
   - Operate strictly at index time on stored Markdown (`raw_text` or `cleaned_raw_text`) — working immediately even on already-uploaded documents.
   - Stitch multi-page tables split across page boundaries, resolve each table's preceding caption or section heading, serialize rows into compact `Table: <caption/section>\n- Col1: Val1 | Col2: Val2` directly inside `chunks.content` (sharpening both pgvector dense embeddings and PostgreSQL `tsv` BM25 search), split large tables strictly on **row boundaries** repeating the `Table:` header on continuation chunks, and retain raw pipe Markdown inside `chunks.metadata_json["raw_table_markdown"]`.

### Dependencies
- **Zero new backend or frontend packages:** Uses existing `numpy>=2.1` and `pymupdf>=1.25` (no `scikit-learn` bloat in the `$0/mo` Docker image).
- **Database Migration:** One lightweight Alembic migration adding nullable `cleaned_raw_text (TEXT)` and `cleaned_page_map (JSONB)` columns to `documents` (populated only on PDFs where `>= 1` recurring header/footer block is detected).

### File Tree
```text
chunk_me/
├── alembic/versions/
│   └── ..._add_cleaned_text_to_documents.py  # Nullable cleaned_raw_text + cleaned_page_map columns
├── src/chunk_me/
│   ├── db/
│   │   └── models.py                         # Mirror cleaned_raw_text / cleaned_page_map on Document
│   ├── schemas/
│   │   ├── documents.py                      # Add cleaned_raw_text / cleaned_page_map to ParseResult; expose has_cleaned_text
│   │   ├── chunking.py                       # Add strip_headers_footers & table_format across all 4 variants + hash compatibility
│   │   └── profiler.py                       # Add header_footer_blocks_stripped & header_footer_samples on DocumentFeatures
│   ├── services/
│   │   ├── pdf_spatial.py                    # New: pure-NumPy 2D DBSCAN in sliding 10-page windows + in-memory PyMuPDF redaction
│   │   ├── table_compressor.py               # New: page-split Markdown table stitcher + caption resolver + row-boundary KV serializer
│   │   ├── parser.py                         # Invoke pdf_spatial inside _parse_pdf_sync (asyncio.to_thread) when headers/footers detected
│   │   ├── analyzer.py                       # Surface header_footer_* metrics & recommend strip_headers_footers / table_format
│   │   └── indexing.py                       # Select cleaned_raw_text vs raw_text + apply Key-Value table compression/row splitting
│   ├── agents/
│   │   └── profiler.py                       # Prompt/schema awareness + deterministic guardrails for strip_headers_footers & table_format
│   └── api/v1/
│       └── documents.py                      # Pass cleaned_raw_text / cleaned_page_map when persisting uploaded PDFs
├── frontend/src/
│   ├── api/types.ts                          # Mirror strip_headers_footers, table_format, has_cleaned_text & header_footer stats
│   └── components/
│       ├── left-pane/
│       │   ├── StrategyForm.tsx              # Per-strategy toggles: "Strip Headers & Footers" + "Compress Tables (Key-Value)"
│       │   ├── IndexList.tsx                 # Display compact "+clean" and "+KV tables" tags in strategy parameter lines
│       │   └── ProfilerCard.tsx              # Surface header/footer strip stats inside Document Structure tooltips/details
│       └── center-pane/
│           ├── PipelineConfigDrawer.tsx      # Compact "+clean" / "+KV tables" tags in duplicate-strategy index dropdowns
│           └── ArenaControls.tsx             # Compact tags in same-strategy diff pills
└── tests/
    ├── unit/
    │   ├── test_pdf_spatial.py               # Sliding-window DBSCAN clustering, chapter-change adaptation, table/heading safety guards
    │   ├── test_table_compressor.py          # Page-split stitching, caption preservation, row-boundary splitting & metadata_json tests
    │   ├── test_chunkers.py                  # Hash backward-compatibility & parent-child / recursive KV table integration
    │   └── test_profiler_agent.py            # Profiler auto-recommendations for strip_headers_footers & table_format
    └── integration/
        └── test_indexing_db.py               # End-to-end persistence of cleaned vs raw & KV table chunks in PostgreSQL
```

### Core Components & Contracts

1. **Pure-NumPy Sliding 10-Page DBSCAN Spatial Filter (`services/pdf_spatial.py`)**:
   - For each PDF page `(width, height)`, extract block tuples `(x0, y0, x1, y1, text)` via `page.get_text("blocks")`.
   - Restrict candidates to margin bands (`y0 / height <= 0.12` or `y1 / height >= 0.88`), normalizing vectors `[x0 / W, y0 / H, y1 / H]`.
   - Evaluate sliding windows `[w, w + 10)` (stride `5`, adapting naturally when chapter names in running headers shift across sections):
     - Cluster margin blocks per band using deterministic pure-NumPy DBSCAN (`eps ≈ 0.045`, `min_samples >= 4` distinct pages within the 10-page window).
     - **Safety Guards:** Never strip blocks that cover multi-line body paragraphs (`len(text) > 160`), span >40% of page height, look like numbered section headings (`^\d+(\.\d+)*\s+[A-Z]`), or intersect Markdown/layout tables unless the normalized text (with digits masked as `#`) repeats across `>= 4` pages in the window.
   - If `header_footer_blocks_stripped > 0`, clone/redact only those matched bounding rects via `page.add_redact_annot(rect)` + `page.apply_redactions(images=0, graphics=0)` on an in-memory PyMuPDF copy and run `pymupdf4llm.to_markdown()` to produce `cleaned_raw_text` and `cleaned_page_map`. Leave non-PDFs and header-free PDFs with `cleaned_raw_text = None`.

2. **Dual Text Storage & Backward-Compatible Config Hashing (`db/models.py`, `schemas/documents.py`, `schemas/chunking.py`)**:
   - Add nullable `cleaned_raw_text` (`Text`) and `cleaned_page_map` (`JSONB`) to `Document` and `ParseResult`; expose `has_cleaned_text: bool` (computed property) on `DocumentSummary`.
   - Extend `RecursiveConfig`, `ParentChildConfig`, `SemanticConfig`, and `MarkdownConfig` with:
     - `strip_headers_footers: bool = False`
     - `table_format: Literal["markdown", "key_value"] = "markdown"`
   - Update `compute_config_hash(config)` to omit default values (`strip_headers_footers is False`, `table_format == "markdown"`, just like `embedding_provider == "gemini"`) so all existing pre-M14 indexes keep identical canonical `config_hash` values.

3. **Key-Value Table Stitcher & Row-Boundary Chunker (`services/table_compressor.py`, `services/indexing.py`)**:
   - **Page-Split Table Stitching:** Detect Markdown pipe tables separated solely by a page boundary (`\n\n` at a `PageSpan` split where the trailing line of page `N` and leading line of page `N+1` are pipe table rows with identical column counts). Merge rows seamlessly, stripping duplicated column-header + separator rows emitted by `pymupdf4llm` on page `N+1`.
   - **Caption & Header Resolution:** Capture up to 2 non-empty preceding lines if they match a `Table N` / bold caption (`**Pinout...**`) or nearest Markdown heading (`## ...`), formatting the block header as `Table: <caption_or_section>`.
   - **Row-Wise Key-Value Serialization & Safe Splitting:** Convert each row into a compact line `- ColA: ValA | ColB: ValB` (skipping empty cells cleanly) directly inside `chunks.content` so dense vector similarity, PostgreSQL `to_tsvector` BM25 (`chunks.tsv`), and grounded LLM prompting all benefit together. Store the original Markdown table string in `chunks.metadata_json["raw_table_markdown"]`.
   - **Row-Boundary Splitting (`max_tokens`):** Never split mid-row. When a serialized table exceeds the target chunk token ceiling (e.g., `chunk_size`, `parent_chunk_size`, or `max_chunk_size`), emit consecutive row-group chunks, each repeating `Table: <caption_or_section>` at the top, and adjust surrounding prose/table spans cleanly across `Recursive`, `Parent-Child`, `Semantic`, and `Markdown` strategies.

4. **Profiler Auto-Recommendation & UI Controls (`agents/profiler.py`, `StrategyForm.tsx`, `IndexList.tsx`, `ProfilerCard.tsx`)**:
   - Extend `DocumentFeatures` with `header_footer_blocks_stripped: int = 0` and `header_footer_samples: list[str] = Field(default_factory=list)`.
   - `DocumentStructureAnalyzer.recommend_heuristic()` and `ProfilerAgent`:
     - Set `strip_headers_footers=True` when `header_footer_blocks_stripped > 0` (explicitly noting stripped running headers in `reasoning`).
     - Set `table_format="key_value"` when `table_line_count >= 25` or `table_ratio >= 0.05`.
   - `StrategyForm.tsx`:
     - Add **`Strip Headers & Footers`** checkbox (disabled with tooltip *"No repeating headers/footers detected in this document"* when `!hasCleanedText` or non-PDF) and **`Compress Tables (Key-Value)`** checkbox (works on any document with Markdown/pipe tables).
   - Surface compact `+clean` and `+KV tables` pills in `IndexList.tsx`, `PipelineConfigDrawer.tsx`, and `ArenaControls.tsx`.

### Verification Steps & Definition of Done
1. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .` -> 0 errors.
2. `uv run pytest -v` -> all unit and integration tests pass (including `test_pdf_spatial.py`, `test_table_compressor.py`, backward-compatible hash tests, and Alembic migration check).
3. `cd frontend && npm run build` -> passes `tsc -b && vite build` with 0 errors.
4. **Arena `Strategy A vs B` & Batch Evaluation Benchmark (`RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf`):**
   - Benchmark `table_format="markdown"` vs `table_format="key_value"` (and `strip_headers_footers=False` vs `True`) on pinout/GPIO/register questions using the Batch Runner scorecard + Langfuse traces, recording results in `docs/DEV_LOG.md`.
5. Append Milestone 14 entry to `docs/DEV_LOG.md`.
