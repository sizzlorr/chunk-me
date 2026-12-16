← [Master Plan](../PLAN.md) · [Prev: M14](milestone-14-spatial-pdf-tables.md) · [Next: M16](milestone-16-configurable-reranker.md)

# Milestone 15: PDF Figure Extraction & Cached Multimodal Vision Indexing

### Goal & Scope
Unlock answers trapped inside wiring schematics, pinout diagrams, architecture charts, and hardware figures (e.g., *"See Figure 11 for wiring instructions"*) by extracting meaningful diagrams offline during PDF upload (`$0` LLM cost), lazily generating structured Vision descriptions during indexing only when opted in, caching captions by image SHA-256 across Redis and PostgreSQL, and surfacing clickable figure previews inside **ChunksInspector**:

1. **Offline PDF Figure Detection & Thumbnail Storage (`POST /upload`, `$0` Cost)**:
   - Detect both embedded raster images (`page.get_images()`) and vector-drawn diagrams (`page.cluster_drawings()`), filtering out small UI icons (`<120×120px`), repeated logos (`>2` pages or duplicate SHA-256), and bounding boxes overlapping tables.
   - Associate nearby `Figure N` captions, assign stable IDs (`FIG-{page}-{idx}`), render compressed WebP/JPEG thumbnails (`<=600px` max side, `<=40 KB` target per figure, capped at `12` figures/document -> `<0.5 MB` max DB footprint), and persist them in a `CASCADE`-deleted `document_figures` table with `vision_description = NULL`.
2. **Opt-In Lazy Vision Indexing (`include_figures: bool = False`)**:
   - Add **`Index Figures (Vision AI)`** toggle to `StrategyForm` (default `False` unless Profiler recommends or user checks it; disabled when `figure_count == 0`).
   - During background indexing when enabled, check `document_figures.vision_description` first, then Redis (`figure_caption:v1:{image_sha256}`), then invoke multimodal Vision (`gemini-3.5-flash-lite` primary via existing `google-genai`, with OpenRouter vision fallback), bounded by `asyncio.Semaphore(2)` and `daily_budget`.
   - Persist each caption immediately to Redis + DB; if Vision hits `429`/timeout/budget cap partway through, fall back to `nearby_caption` text for remaining figures, log a warning, and finish indexing (next indexing run retries only uncaptioned figures).
   - Index figure chunks natively alongside text chunks so Hybrid RRF, FlashRank, `[n]` citations, Near-Miss Cutoff, and Arena `Strategy A vs B` (`Figures ON vs OFF`) work with zero retrieval-SQL changes.
3. **Inline Figure Previews in `ChunksInspector`**:
   - Serve figure thumbnails over an authenticated, session/demo-scoped endpoint and render clickable thumbnail + lightbox previews directly inside retrieved and near-miss figure chunks.

### Dependencies
- **Zero new backend or frontend packages:** Uses installed `pymupdf>=1.25` (`get_images`, `cluster_drawings`, `get_pixmap`), `google-genai>=1.0`, `openai>=1.58`, Redis, and PostgreSQL.
- **Database Migration:** One Alembic migration adding the `document_figures` table (`ON DELETE CASCADE` to `documents`, automatically cleaned up by the existing 24-hour non-demo session TTL sweep).

### File Tree
```text
chunk_me/
├── alembic/versions/
│   └── ..._add_document_figures_table.py     # document_figures table with CASCADE FK to documents
├── src/chunk_me/
│   ├── db/
│   │   └── models.py                         # Add DocumentFigure ORM model & relationship on Document
│   ├── schemas/
│   │   ├── documents.py                      # FigureDraft / FigureSummary schemas; include figure_count on ParseResult
│   │   ├── chunking.py                       # Add include_figures: bool = False across all 4 variants + hash compatibility
│   │   └── profiler.py                       # Add figure_count & figure_samples on DocumentFeatures
│   ├── services/
│   │   ├── llm/
│   │   │   ├── gemini.py                     # Add generate_from_image(...) multimodal wrapper using google-genai Part.from_bytes
│   │   │   └── openrouter.py                 # Add generate_from_image(...) base64 image_url vision helper
│   │   ├── figure_extractor.py               # New: PyMuPDF raster + vector drawing clusterer, icon/logo/table filter & thumbnail encoder
│   │   ├── vision_captioner.py               # New: DB/Redis SHA-256 cached Vision captioner with Semaphore(2), budget & fallback
│   │   ├── parser.py                         # Run figure_extractor inside _parse_pdf_sync and return FigureDraft list
│   │   ├── indexing.py                       # When include_figures=True, caption/reuse figures & append figure ChunkDraft records
│   │   └── analyzer.py                       # Surface figure_count and recommend include_figures when captioned diagrams detected
│   ├── agents/
│   │   └── profiler.py                       # Surface figure advisories (e.g., Vision API quota note when figure_count > 0)
│   ├── api/v1/
│   │   └── documents.py                      # Persist DocumentFigure rows on upload + GET /{document_id}/figures/{figure_id}/image
│   └── main.py                               # Initialize VisionCaptioner in _lifespan and inject into IndexingService
├── frontend/src/
│   ├── api/
│   │   ├── types.ts                          # Mirror include_figures, figure_count & Chunk metadata_json figure fields
│   │   └── client.ts                         # Authenticated fetchFigureBlobUrl(documentId, figureId) using Bearer JWT
│   └── components/
│       ├── left-pane/
│       │   ├── StrategyForm.tsx              # "Index Figures (Vision AI)" toggle (shows detected figure count, disabled if 0)
│       │   ├── IndexList.tsx                 # Compact "+figures" pill in strategy metadata
│       │   └── ProfilerCard.tsx              # Show Figures count in Document Structure tooltips/summary
│       └── right-pane/
│           └── ChunksInspector.tsx           # Inline Bearer-fetched thumbnail + click-to-zoom modal on figure chunks
└── tests/
    ├── unit/
    │   ├── test_figure_extractor.py          # Raster vs vector detection, <120px & >2-page logo filtering, 12-figure cap & size ceiling
    │   ├── test_vision_captioner.py          # DB reuse, Redis SHA-256 cache hit, Gemini->OpenRouter fallback & partial 429 fallback
    │   └── test_documents_api.py             # Session/demo isolation + 404/401 checks on figure image endpoint
    └── integration/
        └── test_indexing_db.py               # Indexing with include_figures=True persists figure chunks & cascades on doc delete
```

### Core Components & Contracts

1. **Offline PDF Figure Extractor (`services/figure_extractor.py`)**:
   - Inspect each PDF page once inside `asyncio.to_thread` during upload:
     - Gather candidate bounding boxes from `page.get_images(full=True)` (mapped via `page.get_image_rects(xref)`) and `page.cluster_drawings()` (PyMuPDF vector schematic clusterer).
     - Merge overlapping candidate rectangles on the same page (`IoU >= 0.4` or containment) so composite vector + raster diagrams become a single figure crop.
     - **Filtering Rules:** Drop tiny boxes (`<120×120` pts), full-page background fills (`>90%` page width and height), repeated logos/watermarks (same raster `xref` or `image_sha256` appearing on `>2` pages), and regions overlapping detected table areas.
     - **Caption & Stable ID:** Search immediately below (then above) each bounding box within ~`72` pts for `Figure N` / `Fig. N` / `Diagram` caption lines; assign `figure_id = f"FIG-{page_number}-{idx}"`.
     - **Compression & Cap:** Render crop via `page.get_pixmap(clip=rect, dpi=144)`, downscale to max `600px` on the longest edge, encode as `image/webp` (fallback `image/jpeg` if Pillow unavailable — PyMuPDF supports PNG/JPEG/PNM natively via `tobytes("jpg", jpg_quality=78)` -> verify WebP/JPEG support in `pymupdf` before coding!), and cap at `12` highest-area/captioned figures per document so total Postgres binary storage per PDF stays `<0.5 MB`.

2. **`DocumentFigure` Table & `ChunkingConfig` Extension (`db/models.py`, `schemas/chunking.py`)**:
   - `document_figures`:
     - `id: UUID (PK)`, `document_id: UUID (FK -> documents.id ON DELETE CASCADE, indexed)`
     - `figure_id: str(32)` (e.g. `"FIG-45-1"`), `page_number: int`, `source_type: str(16)` (`"raster" | "vector"`)
     - `image_sha256: str(64)` (indexed), `media_type: str(32)`, `image_bytes: bytes (LargeBinary)`
     - `width: int`, `height: int`, `nearby_caption: str | None`, `vision_description: str | None`, `vision_model: str | None`, `created_at: datetime`
   - Add `include_figures: bool = False` across all 4 `ChunkingConfig` variants; omit when `False` inside `compute_config_hash()` for 100% backward compatibility with M1–M14 hashes.

3. **Lazy Cached Vision Captioner & Indexing Integration (`services/vision_captioner.py`, `services/indexing.py`)**:
   - Triggered inside `IndexingService.process_index` **only** when `config.include_figures is True` and the document has `DocumentFigure` rows:
     1. If `figure.vision_description` is already persisted on DB (e.g., from an earlier strategy on the same doc), reuse immediately at `$0` cost.
     2. Otherwise check Redis `figure_caption:v1:{figure.image_sha256}` (TTL 7 days); if hit, copy to DB and continue.
     3. Otherwise check `daily_budget` and acquire `asyncio.Semaphore(2)`, invoke multimodal prompt asking for a concise technical description (components, pin labels, data flows, axis values, and exact keywords visible in the image) via `GeminiProvider.generate_from_image()` (`gemini-3.5-flash-lite`), falling back to `OpenRouterProvider.generate_from_image()` if configured. Record Langfuse generation span (`vision_figure_caption`) + USD cost + write immediately to Redis and `document_figures`.
     4. **Partial Failure Fallback:** Catch `429`, `TimeoutError`, budget exhaustion, or provider errors per figure; retain any completed captions, synthesize fallback text from `nearby_caption` for uncaptioned figures (leaving `vision_description = NULL` so future indexing retries them), log a structured warning, and proceed to embed & finish the index cleanly.
   - Index each resolved figure as a `Chunk` (`chunk_level="standard"`, `page_number=figure.page_number`, `section_path=f"Figure {figure.figure_id}"`) with formatted content `[Figure {figure_id} | Page {page_number}]\nCaption: {nearby_caption}\nVisual Summary: {vision_description}` and `metadata_json={"is_figure": True, "figure_id": figure.figure_id, "figure_db_id": str(figure.id), "nearby_caption": figure.nearby_caption, "vision_described": bool(figure.vision_description)}`.

4. **Authenticated Image Endpoint & `ChunksInspector` Preview (`api/v1/documents.py`, `ChunksInspector.tsx`)**:
   - Add `GET /api/v1/documents/{document_id}/figures/{figure_id}/image` validating `is_demo=True OR session_id == current_session.session_id`, returning `Response(content=figure.image_bytes, media_type=figure.media_type, headers={"Cache-Control": "private, max-age=3600"})`.
   - Because `AGENTS.md` prohibits cookie auth and `<img src>` cannot send `Authorization: Bearer <token>`, `frontend/src/api/client.ts` exposes `fetchFigureBlobUrl(documentId, figureId)` using `fetch()` + `URL.createObjectURL(blob)` (cleanly revoked on unmount), allowing `ChunksInspector.tsx` to display an inline clickable diagram thumbnail and lightbox zoom view on both retrieved and near-miss figure chunks.

### Verification Steps & Definition of Done
1. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .` -> 0 errors.
2. `uv run pytest -v` -> all unit and integration tests pass (including `test_figure_extractor.py`, `test_vision_captioner.py`, figure endpoint auth/isolation tests, and cascade-delete DB tests).
3. `cd frontend && npm run build` -> passes `tsc -b && vite build` with 0 errors.
4. **Arena `Strategy A vs B` Benchmark:** Compare `include_figures=False` vs `include_figures=True` on a diagram-heavy PDF (`"What does Figure X show / how is component Y wired?"`) via Batch Evaluation & Langfuse traces, documenting caption hit-rate, citation accuracy, and token cost in `docs/DEV_LOG.md`.
5. Append Milestone 15 entry to `docs/DEV_LOG.md`.
