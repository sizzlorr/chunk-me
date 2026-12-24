# Engineering Challenges & Production Post-Mortems

A living engineering log of real-world RAG failure modes, production bugs, and architectural trade-offs encountered while building **ChunkMe**.

### Entry Template
Each case follows a 5-part post-mortem structure:
1. **Context** — System components, data shape, and test/production conditions.
2. **Symptom** — User-visible or retrieval/evaluation failure observed.
3. **Root Cause** — Underlying mechanism verified in code and telemetry.
4. **Solution** — Targeted engineering changes across the pipeline.
5. **Verification / Impact** — Regression tests, static checks, and operational impact.

---

## Case #1: PDF Layout-Inferred Markdown Headers, Orphan Header Chunks & Profiler Strategy Skew

### Context
During live Model Arena testing on a multi-page PDF resume (`Ihor Vedmedenko - CV_P.pdf`), the ingestion pipeline converted PDF layout to Markdown via `pymupdf4llm`, analyzed structural metrics in `DocumentStructureAnalyzer`, selected a chunking strategy through the LangGraph `ProfilerAgent`, and indexed chunks for Hybrid Retrieval (dense `gemini-embedding-001` + PostgreSQL sparse FTS fused via RRF + local FlashRank reranking).

### Symptom
When querying the resume for commercial work history:
- Side runs using the Profiler-recommended `markdown` strategy returned incomplete or missing career details (missing earlier roles such as `Hotelfriend / STUDY.UA` or diluting `Trinetix` context).
- Side runs on the exact same PDF using `semantic` chunking separated individual job entries cleanly and answered accurately.

### Root Cause
Inspection of the parser, chunker, and profiler revealed three compounding failure modes:
1. **PDF-to-Markdown heading fidelity loss (`pymupdf4llm`):** Top-level section headings (`## Commercial Work Experience`) were converted into ATX headers, while bold sub-headings inside the section (`**Trinetix - Full-Stack Software Engineer**`, `**Earlier Experience ... (Hotelfriend, STUDY.UA)**`) remained plain bold text without `###`.
2. **Orphan header-only chunks & uncontextualized sub-splits (`../src/chunk_me/services/chunkers/markdown.py`):**
   - With `strip_headers=False`, an ATX header followed immediately by another ATX header or a page boundary emitted a ~3-token standalone chunk (`"## Commercial Work Experience"`). In hybrid retrieval, short exact lexical matches receive disproportionately high sparse (`ts_rank_cd`) and cosine scores, crowding out actual body chunks in top-$k$ / RRF.
   - When an oversized section exceeded `max_chunk_size`, `MarkdownHeaderChunker` called `split_text_recursive_with_offsets` with `chunk_overlap=0` and no section breadcrumb on sub-chunks `2..N`, severing later job entries from their section heading.
3. **PDF synthetic-header blindness in the Profiler (`../src/chunk_me/services/analyzer.py`, `src/chunk_me/agents/profiler.py`):**
   - `DocumentStructureAnalyzer` and `_PROFILER_SYSTEM_PROMPT` treated `pymupdf4llm`-inferred ATX headers identically to native `.md` documents, lacking any signal for standalone bold sub-headings (`bold_subheading_count`) or heavily skewed section token lengths (`max_section_tokens`).

### Solution
1. **Hardened `MarkdownHeaderChunker` ([src/chunk_me/services/chunkers/markdown.py](../src/chunk_me/services/chunkers/markdown.py)):**
   - Added `section_has_body` and `pending_header_lines` tracking so empty parent/ancestor headers merge forward into their first non-empty child section (preserving `Parent > Child` `section_path`), while empty sibling/trailing orphan headers produce zero standalone header-only chunks.
   - Updated oversized section sub-splitting to preserve bounded overlap (`min(64, max_chunk_size // 8)`) and prepend compact `[section_path]` breadcrumbs onto continuation chunks `2..N` while respecting the `max_chunk_size` token ceiling.
2. **Added PDF Structure-Skew Telemetry ([src/chunk_me/schemas/profiler.py](../src/chunk_me/schemas/profiler.py), [src/chunk_me/services/analyzer.py](../src/chunk_me/services/analyzer.py), [frontend/src/api/types.ts](../frontend/src/api/types.ts)):**
   - Extended `DocumentFeatures` with `bold_subheading_count` (standalone `**Title**` lines outside code fences, tables, and lists) and `max_section_tokens` (largest ATX-delimited section).
   - Updated `DocumentStructureAnalyzer.recommend_heuristic()` so PDFs with `bold_subheading_count >= 3` or skewed `max_section_tokens > 800` route to `SemanticConfig` instead of `MarkdownConfig`, while native `.md` files and cleanly structured PDFs retain `MarkdownConfig`.
3. **Calibrated Profiler Agent Prompt ([src/chunk_me/agents/profiler.py](../src/chunk_me/agents/profiler.py)):**
   - Updated `_PROFILER_SYSTEM_PROMPT` to warn the LLM that `detected_format == 'pdf'` ATX headers are layout-inferred and to prefer `'semantic'` when `bold_subheading_count >= 3` or `max_section_tokens > 800`.

### Verification / Impact
- Added targeted regression tests in [tests/unit/test_chunkers.py](../tests/unit/test_chunkers.py) (`test_markdown_chunker_eliminates_orphan_headers_and_preserves_hierarchy`, `test_markdown_chunker_oversized_section_adds_overlap_and_breadcrumbs`) and [tests/unit/test_analyzer.py](../tests/unit/test_analyzer.py) (`test_analyzer_detects_pdf_bold_subheadings_and_recommends_semantic`).
- Verified full backend/frontend suite (`ruff check`, `ruff format --check`, `mypy --strict`, `pytest`, `npm run build`).
- **Operational Note:** Existing PDF documents already stored in PostgreSQL should be re-indexed to regenerate chunks without orphan headers and evaluate the updated Profiler recommendation.


---

## Case #2: Neon Scale-to-Zero Idle SSL Disconnect in LangGraph `AsyncPostgresSaver` Pool

### Context
ChunkMe uses two PostgreSQL connection pools against serverless Neon Postgres:
- SQLAlchemy's `AsyncEngine` (`asyncpg`) with `pool_pre_ping=True` and `pool_recycle=300` for application ORM and hybrid RRF queries.
- `psycopg_pool.AsyncConnectionPool` for LangGraph's `AsyncPostgresSaver` HITL checkpointer (`POST /api/v1/documents/upload`, `POST /api/v1/documents/{id}/approve`, and `GET /api/v1/documents/{id}/profiler`).

### Symptom
After leaving the backend idle beyond Neon's ~5-minute compute suspend timeout, uploading a document via `POST /api/v1/documents/upload` failed with HTTP `500` inside `ProfilerAgent.start_profile()`:
- `[warning] discarding closed connection: <psycopg.AsyncConnection [BAD]> [psycopg.pool]`
- `psycopg.OperationalError: consuming input failed: SSL connection has been closed unexpectedly` at `AsyncPostgresSaver.aget_tuple()`.

### Root Cause
Unlike SQLAlchemy's engine (`pool_pre_ping=True`, `pool_recycle=300`), the inline `AsyncConnectionPool` in [src/chunk_me/main.py](../src/chunk_me/main.py) used `min_size=1` and default `psycopg_pool` settings (`check=None`, `max_idle=600.0`, `max_lifetime=3600.0`, no TCP keepalives). When Neon suspended idle compute and terminated the underlying TLS socket, `AsyncConnectionPool` handed that dead cached connection to `AsyncPostgresSaver.aget_tuple()` without pre-checking it, crashing the request on the first query (`[BAD]` was only detected on return/rollback).

### Solution
1. Extracted `create_checkpoint_pool(settings)` in [src/chunk_me/core/database.py](../src/chunk_me/core/database.py) and wired it into [src/chunk_me/main.py](../src/chunk_me/main.py):
   - Enabled `check=AsyncConnectionPool.check_connection` so `psycopg_pool` executes a lightweight pre-ping before lending any pooled connection and transparently replaces dead SSL connections.
   - Set `min_size=0`, `max_lifetime=float(settings.db_pool_recycle_seconds)` (`300s`), and `max_idle=min(180.0, max_lifetime)` (`180s`) so idle connections close cleanly before Neon's suspend window.
   - Enabled PostgreSQL libpq TCP keepalives (`keepalives=1`, `keepalives_idle=30`, `keepalives_interval=10`, `keepalives_count=3`) in `kwargs`.

### Verification / Impact
- Added unit regression test `test_create_checkpoint_pool_enables_neon_pre_ping_and_idle_recycling` in [tests/unit/test_config.py](../tests/unit/test_config.py).
- Verified `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, and `uv run pytest -v` (including live Neon integration tests in [tests/integration/test_profiler_postgres.py](../tests/integration/test_profiler_postgres.py)).


---

## Case #3: Free-Tier Embedding Quota Exhaustion (`429 RESOURCE_EXHAUSTED`) on 50-Page PDF with Semantic Chunking

### Context
Indexing a 7 MB, 50-page digital PDF using the `semantic` chunking strategy against Gemini Free Tier (`gemini-embedding-001`, 100 `EmbedContent` requests/minute limit).

### Symptom
- `DocumentIndex` transitioned to `failed` with a raw multi-line Google RPC JSON payload overflowing horizontally off the Left Pane strategy card (`429 RESOURCE_EXHAUSTED ... EmbedContentRequestsPerMinutePerUserPerProjectPerModel-FreeTier, limit: 100, retryDelay: '56s'`).

### Root Cause
1. **Unwindowed sentence probes in `SemanticChunker` ([src/chunk_me/services/chunkers/semantic.py](../src/chunk_me/services/chunkers/semantic.py)):** `pymupdf4llm` Markdown on a 50-page PDF yields thousands of line-break/sentence fragments (`>2,000+` items), triggering ~35–50 embedding batches just to compute breakpoints—followed by another pass to embed final chunks.
2. **Short jitter retries vs. 60-second API quota windows ([src/chunk_me/services/embeddings.py](../src/chunk_me/services/embeddings.py)):** `GeminiEmbeddingService` retried `429` with `tenacity` exponential jitter capped at `8.0s` (total ~10s across 3 attempts) while concurrent batches fired in parallel via `asyncio.gather`, failing long before Gemini's `retryDelay: 56s` window reset.
3. **All-or-nothing Redis cache write:** Redis `MSET` happened only after all `asyncio.gather` batches finished, discarding vectors from already-completed batches when a later batch hit `429`.
4. **Raw RPC exception string in `IndexList.tsx`:** Failed index cards dumped unformatted trace/JSON strings with unbroken URLs that clipped past the sidebar width.

### Solution
1. **Adaptive Probe Windowing ([src/chunk_me/services/chunkers/semantic.py](../src/chunk_me/services/chunkers/semantic.py)):** When a document exceeds `80` sentences, `_group_sentences_into_windows()` coalesces consecutive fragments into compact ~`48–96` token probe windows before embedding, reducing embedding API requests by an order of magnitude while keeping exact character offsets.
2. **Quota-Aware `retryDelay` Backoff, Shared Cooldown & Per-Batch Redis Caching ([src/chunk_me/services/embeddings.py](../src/chunk_me/services/embeddings.py)):**
   - Added `extract_quota_retry_delay()` parsing Gemini `retryDelay` / `retry in` hints (`+2s` buffer) and a shared `_cooldown_until` gate across concurrent batches.
   - Moved Redis cache persistence (`_write_cache`) and spend recording inside each batch worker so completed batches survive partial failures and skip re-embedding on **Retry**.
3. **Friendly Wrapped Indexing Errors ([frontend/src/components/left-pane/IndexList.tsx](../frontend/src/components/left-pane/IndexList.tsx)):** Added `formatIndexError()` translating `429`/`503`/`401` errors into actionable messages with a wrapped, expandable **Technical details** toggle.

### Verification / Impact
- Added regression tests in [tests/unit/test_chunkers.py](../tests/unit/test_chunkers.py) (`test_semantic_chunker_groups_large_document_sentences_into_windows`) and [tests/unit/test_embeddings.py](../tests/unit/test_embeddings.py) (`test_embedding_persists_completed_batches_on_partial_failure`, `test_embedding_respects_quota_429_retry_delay`).
- Verified `npm --prefix frontend run build`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, and `uv run pytest -v`.


---

## Case #4: LLM-as-a-Judge False-Positive Hallucinations from Context Truncation & Joint Pairwise Prompting

### Context
Live evaluation in the Arena (`ArenaEvaluator` in [src/chunk_me/services/evaluator.py](../src/chunk_me/services/evaluator.py)) grades Side A and Side B responses against retrieved chunks immediately after `streams_done` and emits `event: eval_result`.

### Symptom
- Models generating completely factual, grounded answers with valid `[n]` citations—especially when paraphrasing or synthesizing across retrieved chunks—were flagged with low faithfulness or false-positive hallucination notes.
- In `strategy_comparison` mode (where Side A and Side B retrieve different chunk sets `[1..k]`), the judge occasionally mixed up passage numbers across sides or contradicted `CitationCheckResult`.

### Root Cause
1. **Asymmetric context truncation (`_CHUNK_EXCERPT_CHARS = 600`):** `build_grounded_rag_prompt()` sent full chunks plus `(Page X | Section Y)` headers to the generators, whereas `_format_passages()` in `evaluator.py` truncated every chunk at `600` characters, collapsed newlines into spaces, and stripped page/section metadata—hiding 70–90% of cited evidence from the judge.
2. **Score-before-reasoning schema (`_JudgeLLMOutput`):** Emitting `faithfulness` floats before `notes`/`reasoning` caused lightweight models to guess a penalty first and post-hoc rationalize it.
3. **Uncalibrated pairwise prompt:** Grading Side A and Side B together in one `gemini-3.5-flash-lite` prompt lacked explicit paraphrasing/entailment/abstention rules and induced cross-side context bleed and artificial score contrast.

### Solution
1. **Context Parity (`format_retrieved_passages`):** Aligned judge passage formatting 1-to-1 with `build_grounded_rag_prompt()` (`[idx] (Page X | Section Y)\n<content>`, full text preserved up to a `12,000`-char safety ceiling).
2. **Decoupled Parallel Single-Side Evaluation (Option B):** Replaced the joint pairwise call with two independent parallel single-side calls in `asyncio.TaskGroup` (`_SingleSideJudgeOutput`), eliminating cross-side `[n]` confusion and position bias, then derived a score-consistent `winner` and summary `reasoning`.
3. **Evidence-First Schema & Calibrated Rubric:** Reordered `_SingleSideJudgeOutput` to output `is_abstention`, `unsupported_claims`, and `notes` *before* numeric scores, explicitly permitting paraphrasing/cross-chunk synthesis and honest abstentions (`is_abstention=true` → `faithfulness=1.0` without zeroing `citation_accuracy`).
4. **Judge Model Selector + Multi-Provider Support:** Implemented `OpenRouterProvider.generate_structured()`, added `judge_model` override support on `ArenaStreamRequest` / `ArenaRetrySideRequest` (defaulting to `gemini-3.5-flash-lite`), and exposed a **Judge Model** dropdown in [ArenaControls.tsx](../frontend/src/components/center-pane/ArenaControls.tsx).

### Verification / Impact
- Updated [tests/unit/test_evaluator.py](../tests/unit/test_evaluator.py) and [tests/unit/test_arena.py](../tests/unit/test_arena.py) verifying full-context parity past 1,000 chars, abstention citation handling, single-side judge fallback isolation, and OpenRouter structured judge routing.
- Verified `npm --prefix frontend run build`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, and `uv run pytest -v`.


---

## Case #5: OpenRouter Structured Output Validation Failure in LLM Judge (`_SingleSideJudgeOutput`)

### Context
Arena live evaluation using `anthropic/claude-haiku-5.5` via OpenRouter (`OpenRouterProvider.generate_structured()`) calling `ArenaEvaluator._evaluate_side()` in parallel for Side A and Side B with `_SingleSideJudgeOutput`.

### Symptom
- Side B succeeded on `_SingleSideJudgeOutput`, while Side A failed with `LLMProviderError: OpenRouter structured JSON validation failed: 3 validation errors for _SingleSideJudgeOutput` (`faithfulness`, `answer_relevancy`, and `citation_accuracy` reported missing while `unsupported_claims`, `missing_details`, and `notes` were present).
- Because Side A fell back to heuristic scoring (`used_fallback: true`) while Side B did not, `ArenaEvaluator._derive_verdict()` returned an inconclusive `tie` verdict instead of completing the LLM comparison.

### Root Cause
1. **Weak `response_format` constraint (`json_object`):** `OpenRouterProvider.generate_structured()` sent `response_format={"type": "json_object"}`, which only guarantees syntactically valid JSON rather than schema-enforced required top-level fields.
2. **Non-deterministic sampling without `temperature`:** `anthropic/claude-haiku-5.5` has `supports_temperature=False` in [src/chunk_me/services/llm/catalog.py](../src/chunk_me/services/llm/catalog.py), causing `_resolve_temperature()` to omit `temperature` and allowing parallel judge calls to vary in JSON structure (dropping or nesting the three numeric score fields).
3. **Zero validation retry & prompt ambiguity:** Pydantic `model_validate_json()` ran once outside any retry loop, raising immediately on the first schema miss without attempting a corrective repair turn, while `_SINGLE_SIDE_JUDGE_PROMPT` / `_SINGLE_SIDE_JUDGE_PROMPT_NO_CITATIONS` did not explicitly prohibit nesting scores under a `scores` key.

### Solution
1. **Strict `json_schema` Mode with Graceful Fallback ([src/chunk_me/services/llm/openrouter.py](../src/chunk_me/services/llm/openrouter.py)):**
   - Added `_normalize_strict_schema()` and `_build_json_schema_response_format()` to send `response_format={"type": "json_schema", "json_schema": {"name": ..., "strict": True, "schema": ...}}` (`additionalProperties: False`, all properties in `required`), falling back to `openai.omit` + provider ignore when an upstream returns `400`/`403`/`404` for `response_format`.
   - Added `_extract_json_payload()` and a 1-shot validation repair retry (up to 2 attempts within the same timeout budget) that feeds Pydantic's exact `ValidationError` back to the model and aggregates token usage across both turns, while re-raising `LLMProviderError` directly without double-wrapping.
2. **Schema & Prompt Hardening ([src/chunk_me/services/evaluator.py](../src/chunk_me/services/evaluator.py)):**
   - Updated `_SINGLE_SIDE_JUDGE_PROMPT` and `_SINGLE_SIDE_JUDGE_PROMPT_NO_CITATIONS` to require a flat top-level JSON object with all seven fields present.
   - Added `@model_validator(mode="before")` (`_flatten_nested_scores`) on `_SingleSideJudgeOutput` to unwrap a nested `"scores"` object when present.

### Verification / Impact
- Updated `test_openrouter_generate_structured_retries_without_response_format_on_404_400` and added `test_openrouter_generate_structured_repairs_validation_failure_and_sums_tokens` and `test_single_side_judge_output_flattens_nested_scores_dict` in [tests/unit/test_evaluator.py](../tests/unit/test_evaluator.py).
- Verified `uv run ruff format --check .`, `uv run ruff check .`, `uv run mypy .`, and `uv run pytest -v`.


---

## Case #6: Two-Row Table Header Flattening, Alphanumeric Captions & HTML `<br>` Artifacts in KV Compression

### Context
Benchmarking `table_format="key_value"` (`recursive_norm_kv`) in `experiments/2026-12-18-kv-reranker-ablation` on the 39-page BLS report (`US-THE-EMPLOYMENT-SITUATION-NOV-2026.pdf`), comparing FlashRank ONNX against `LLMListwiseReranker` (`openai/gpt-4.1-mini` generator and judge).

### Symptom
On `Table A-5` (`q3` and `q5`, Run `054c60cb-b5a3-429a-8f89-185d71906598`, Langfuse Trace `d92b44cb5cc23e27d87c54e05f04178e`), both the generator and `LLM-as-a-Judge` misread column-to-year and column-to-demographic mappings (e.g., swapping `Nov. 2025` vs. `Nov. 2026` or interpreting `37` as "unemployed men only"). On `q5`, this produced a false-positive win for FlashRank ONNX (`1.0 / 1.0`) over `LLMListwiseReranker` (`0.8 / 0.8`), even though `LLMListwiseReranker` retrieved `5/5` chunks from `Table A-5` including the column header chunk at `final_rank=1`.

### Root Cause
1. **Single-row header assumption (`../src/chunk_me/services/table_compressor.py`):** `_serialize_kv_table()` mapped cells exclusively against the single Markdown line above `|---|...|`. On merged two-row PDF headers (`||Total<br>||Men<br>||Wom<br>|en<br>|` above `|Employment status|Nov. 2025|Nov. 2026|...`), sub-columns fell back to positional placeholders (`Col3`, `Col5`) while the period sub-header became a separate body row (`Total<br>: 38 | Col3: 37 | Men<br>: 35 | Col5: 33 | Wom<br>: 2.4 | en<br>: 2.7`).
2. **Naive forward-fill insufficiency across shifted PDF headers:** Auditing all 32 tables showed `pymupdf4llm` also shifts and splits super-headers mid-word across adjacent columns (e.g., `| | | Not season | ally adjusted | ...`, `| | I | ndex of ag | gregate we | ekly hours |`).
3. **Leaking HTML & dot residuals:** Residual `<br>`, `<sup>...</sup>`, `<mark>...</mark>`, and leading `..` dot-leader fragments leaked into KV keys and values.
4. **Numeric-only caption regex:** `_TABLE_CAPTION_RE` (`Table\s+\d+`) missed alphanumeric captions (`Table A-5`, `Table B-1`, `Summary table A`), falling back to generic `HOUSEHOLD DATA` / `ESTABLISHMENT DATA` captions.

### Solution
1. **HTML/Layout Cell Normalization ([src/chunk_me/services/table_compressor.py](../src/chunk_me/services/table_compressor.py)):** Added `_clean_table_cell()` to normalize `<br>` to spaces, strip `<mark>`, `<sup>...</sup>`, bold `**`/`__` in headers, and leading 2–4-dot PDF residuals before numbers (`.. 41` → `41`) while preserving decimals.
2. **Cycle-Driven Two-Row Header Flattening:** Added `_is_subheader_row()`, `_join_header_fragments()`, and `_flatten_two_row_headers()` to detect two-row headers, infer super-column spans from repeating sub-headers (e.g. `Nov. 2025`) with a contiguous-span fallback, stitch mid-word splits (`Wom` + `en` → `Women`, `Not season` + `ally adjusted` → `Not seasonally adjusted`), and emit semantic keys like `Total (Nov. 2025)` and `Women (Nov. 2026)`.
3. **Alphanumeric Table Caption Resolution:** Expanded `_TABLE_CAPTION_RE` and `_resolve_table_caption()` (4-line lookback skipping `[ Numbers in thousands ]` and generic `HOUSEHOLD DATA` / `ESTABLISHMENT DATA` headers) while keeping `raw_table_markdown` intact in chunk metadata.

### Verification / Impact
- Added `test_compress_markdown_tables_flattens_two_row_headers_and_strips_html_artifacts` and `test_compress_markdown_tables_flattens_shifted_headers_and_ignores_wrapped_row_labels` in [tests/unit/test_table_compressor.py](../tests/unit/test_table_compressor.py).
- Verified across all 32 tables of `US-THE-EMPLOYMENT-SITUATION-NOV-2026.pdf`: `0` HTML tag leaks (`<br>`, `<sup>`, `<mark>`) and `0` anonymous `ColN:` placeholders.
- **Operational Note:** Because `compute_config_hash()` hashes `ChunkingConfig` parameters rather than parser code, existing PostgreSQL `recursive_norm_kv` indexes created prior to this fix must be deleted and re-indexed to regenerate clean chunks.


---

## Case #7: Orphaned Table Sub-Section Header Split Across 512-Token Chunk Boundary

### Context
`Table A-5` (`q5`, Run `054c60cb-b5a3-429a-8f89-185d71906598`, Langfuse Trace `d92b44cb5cc23e27d87c54e05f04178e`) on `table_format="key_value"` with `RecursiveConfig(chunk_size=512)`.

### Symptom
When querying November 2026 `NONVETERANS` unemployment figures (`5,864` unemployed, `3.7%` rate), neither `FlashRank` nor `LLMListwiseReranker` surfaced the target rows in `top-5`. Both retrieved `chunk_index=76` ending with `- Col1: **NONVETERANS, 18 years and over**` plus population/labor-force rows, while the `Unemployed` and `Unemployment rate` rows landed in `chunk_index=77` without the `NONVETERANS` keyword—causing both models to substitute numbers from the preceding veteran subgroup (`38` / `37` thousand).

### Root Cause
1. **Sub-section-blind token splitting ([src/chunk_me/services/chunkers/kv_tables.py](../src/chunk_me/services/chunkers/kv_tables.py)):** `split_kv_table_row_groups()` grouped serialized KV lines strictly by `count_tokens(...) <= budget` without recognizing intra-table group headers, allowing chunks to terminate right after a group header or detach continuation rows from their active group label.
2. **Wrapped industry names vs. true sub-headers:** Auditing all 32 BLS tables showed that wrapped multi-line row labels (e.g., `Securities, commodity contracts, funds,<br>trustsandotherfinancialvehicles` in `Table B-1`) also appear as single-populated-cell pipe rows and must not be misclassified as sub-section headers.

### Solution
1. **Filtered Sub-Section Detection ([src/chunk_me/services/table_compressor.py](../src/chunk_me/services/table_compressor.py)):** Added `_is_subsection_header_row()` emitting `Sub-section: <label>` for bold (`**...**`/`__...__`), ALL-CAPS, or `Continued` single-cell rows while rejecting wrapped fragments (trailing `,`/`-`/`and`/`or` or smashed lowercase tokens).
2. **Orphan Avoidance & Active Sub-Section Propagation ([src/chunk_me/services/chunkers/kv_tables.py](../src/chunk_me/services/chunkers/kv_tables.py)):** Updated `split_kv_table_row_groups()` (shared by both `Recursive` and `ParentChild`) to carry trailing 0-row or 1-row sub-section headers forward onto the next chunk and prepend the active `Sub-section: <group>` line beneath `Table: <caption>` on continuation chunks within token budget.

### Verification / Impact
- Added `test_split_kv_table_rows_avoids_orphan_subsection_and_propagates_active_header` in [tests/unit/test_table_compressor.py](../tests/unit/test_table_compressor.py) covering both `RecursiveConfig` and `ParentChildConfig`.
- Verified on `US-THE-EMPLOYMENT-SITUATION-NOV-2026.pdf`: `Table A-5` `NONVETERANS` rows (`5,864` and `3.7`) now reside in a continuation chunk explicitly prefixed with `Table: Table A-5...` and `Sub-section: NONVETERANS, 18 years and over`.
- Verified `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, and `uv run pytest`.


---

## Case #8: Truncated Side-Margin & Wrapped Multi-Line PDF Figure Captions in `figure_extractor.py`

### Context
Benchmarking M15 `include_figures=True` on the 54-page Raspberry Pi datasheet (`RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf`, 12 numbered figures) across 6 batches / 60 realistic developer queries (`experiments/2026-12-24-include-figures-pico-sdk`, `qwen/qwen3.7-flash` generator & `llm_listwise` reranker, `deepseek/deepseek-v4.1-flash` judge, `openai/text-embedding-3-small` embeddings, FlashRank ONNX `ms-marco-MiniLM-L-12-v2`).

### Symptom
- Every extracted figure caption was truncated to its first 2–3 words (e.g., `"Figure 1. Enabling a"`, `"Figure 3. Connecting"`, `"Figure 12. Wiring two"`), stripping key technical terms from both the indexed chunk `Caption:` line and the `VisionCaptioner` prompt.
- `Figure 2` (p. 12, Raspberry Pi 4 ↔ Pico UART0) received `nearby_caption=None` and lost its caption-priority slot inside `max_figures=12` to uncaptioned code-block vector boxes.
- On `b2/q8` (Run `743b20af-3b75-4301-bd2b-d9ababe8e501`), `parent_child_figures` delivered `FIG-49-1` at `final_rank=2` yet falsely abstained (`F=1.0, R=0.1, abs=True`) because `"UART0 TX to UART1 RX and UART0 RX to UART1 TX"` had been cut off and the Fritzing breadboard image contained no `"UART"` text. On `b1/q5` (Run `904904ac-a833-41dd-a509-d76ca10cb481`), `FIG-20-1` fell to `near_miss_chunks` (`raw_rank=20 -> final_rank=7`), and on `b5/q1` (Run `f31c54bf-d661-4905-931b-822dcd1ed480`), `llm_listwise` dropped `FIG-11-1` out of top-8.

### Root Cause
1. **Above/below-only placement geometry ([src/chunk_me/services/figure_extractor.py](../src/chunk_me/services/figure_extractor.py)):** `_find_nearby_caption()` only checked `by0 >= cand.y1 - 8.0` (below) and `cand.y0 >= by1 - 8.0` (above), ignoring left/right side-margin caption columns (`x0=56..108` beside figures at `x0=115..433`). Side-margin Line 1 only accidentally matched the `above` tolerance by `~0.3 pt`, while Page 12 (`y0=82.8` inside `cand.y0=56.9..452.7`) missed completely.
2. **Single-block caption assumption:** PyMuPDF splits narrow margin captions into separate per-line text blocks (`gap ~3.3 pt`), so returning a single matching block discarded lines `2..N`.
3. **Permissive caption regex & multi-line block height inflation:** `_CAPTION_RE` (`\s*.+`) could match bare inline prose references like `"Figure 1."`, and using raw block height (`sy1 - sy0`) on multi-line PyMuPDF seed blocks inflated the vertical gap threshold and risked swallowing unrelated body paragraphs below a caption.

### Solution
1. **Side-Margin Detection ([src/chunk_me/services/figure_extractor.py](../src/chunk_me/services/figure_extractor.py)):** Extended `_find_nearby_caption()` to detect left/right side-margin captions (`_SIDE_CAPTION_MAX_DISTANCE_PTS = 72.0`, `_SIDE_CAPTION_VERTICAL_TOLERANCE_PTS = 16.0`) with deterministic placement priority `below -> side -> above`.
2. **Column-Aware Multi-Line Stitching:** Added `_matches_caption_column()`, `_stitch_caption_lines()`, and `_join_caption_parts()` to filter blocks by the caption's column before walking vertically (preventing interleaved body prose from breaking stitching), merge up to `_CAPTION_MAX_LINES = 8` consecutive lines using line-count-normalized `line_h`, stop on `_CAPTION_STOP_RE`, and preserve intra-word hyphens (`Pico-` + `series` → `Pico-series`).
3. **Tightened Caption Regex:** Updated `_CAPTION_RE` to require descriptive content after the optional figure number so bare prose references (`"Figure 1."`) are ignored.

### Verification / Impact
- Added regression tests `test_extract_pdf_figures_stitches_multiline_left_margin_caption` and `test_extract_pdf_figures_stitches_multiline_below_caption` in [tests/unit/test_figure_extractor.py](../tests/unit/test_figure_extractor.py) and passed `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, and `uv run pytest tests/unit/test_figure_extractor.py tests/unit/test_figure_api.py`.
- Re-ran the exact 20-question / 6-batch benchmark apples-to-apples (`experiments/2026-12-24-include-figures-v2-captions`, `/results/include-figures-v2-captions`, `60/60` queries, `$0.016467`) after deleting the v1 document and clearing all `12` `figure_caption:v1:*` Redis keys:
  - All `10` unique numbered figures extracted full untruncated captions (including `FIG-12-1` on p. 12 and full `UART0 TX to UART1 RX` on `FIG-49-1`).
  - Total Side B failures dropped **`-75%`** (`8 → 2`): `b2` (`parent_child_figures` + `$0` FlashRank) hit **`Faithfulness=1.00, Answer Relevancy=1.00, False Abstentions=0, Wins 8/0/2`** (fixing `b2/q8` Run `f8762cfd-40c6-4b1a-995b-fec092c66e80` with `FIG-49-1` at `rank 1`); `b1` `Recall@5` jumped `0.9083 → 0.9750` (`b1/q5` `FIG-20-1` moved `raw_rank=20 -> final_rank=7` to `raw_rank=4 -> final_rank=1`); `b5` `Recall@5` jumped `0.8875 → 0.9875` (`b5/q1` `FIG-11-1` moved to `rank 1`); `b6` held `100%` (`10/10`) abstention pass rate.
- **Operational Note:** Existing PDF documents parsed prior to this fix must be re-uploaded/re-parsed and their `figure_caption:v1:*` Redis keys cleared so both `document_figures.nearby_caption` and cached Vision prompts pick up full captions.
