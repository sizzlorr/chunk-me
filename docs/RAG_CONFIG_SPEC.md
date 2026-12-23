# RAG Configuration & Experimentation Specification

> **Purpose:** Complete, schema-verified reference of every user-tunable configuration across ChunkMe's 4 RAG pipeline stages (Chunking, Retrieval, Prompt/Generation, and Arena/Evaluation/Batch), plus an **AI Agent Experimentation Playbook** for formulating hypotheses, generating targeted test questions, and interpreting telemetry.
>
> **Sources of Truth:**
> - Chunking schemas & hash: [`src/chunk_me/schemas/chunking.py`](../src/chunk_me/schemas/chunking.py)
> - Document & figure schemas: [`src/chunk_me/schemas/documents.py`](../src/chunk_me/schemas/documents.py)
> - Config preset schemas: [`src/chunk_me/schemas/presets.py`](../src/chunk_me/schemas/presets.py)
> - Retrieval schemas: [`src/chunk_me/schemas/retrieval.py`](../src/chunk_me/schemas/retrieval.py)
> - Arena & pipeline schemas: [`src/chunk_me/schemas/arena.py`](../src/chunk_me/schemas/arena.py)
> - Eval & query generator schemas: [`src/chunk_me/schemas/evals.py`](../src/chunk_me/schemas/evals.py), [`src/chunk_me/schemas/query_generator.py`](../src/chunk_me/schemas/query_generator.py)
> - Model catalog & server defaults: [`src/chunk_me/core/model_catalog.py`](../src/chunk_me/core/model_catalog.py), [`src/chunk_me/services/llm/catalog.py`](../src/chunk_me/services/llm/catalog.py), [`src/chunk_me/core/config.py`](../src/chunk_me/core/config.py)
> - Frontend presets & UI controls: [`frontend/src/utils/pipelineConfig.ts`](../frontend/src/utils/pipelineConfig.ts), [`HitlApprovalCard.tsx`](../frontend/src/components/left-pane/HitlApprovalCard.tsx), [`StrategyForm.tsx`](../frontend/src/components/left-pane/StrategyForm.tsx), [`PreprocessingFields.tsx`](../frontend/src/components/left-pane/strategy-form/PreprocessingFields.tsx), [`PresetBar.tsx`](../frontend/src/components/presets/PresetBar.tsx), [`PipelineConfigDrawer.tsx`](../frontend/src/components/center-pane/PipelineConfigDrawer.tsx), [`ModeSetupSection.tsx`](../frontend/src/components/center-pane/pipeline-config/ModeSetupSection.tsx), [`PipelineSettingsPanel.tsx`](../frontend/src/components/center-pane/pipeline-config/PipelineSettingsPanel.tsx), [`RetrievalSettingsSection.tsx`](../frontend/src/components/center-pane/pipeline-config/RetrievalSettingsSection.tsx), [`GenerationSettingsSection.tsx`](../frontend/src/components/center-pane/pipeline-config/GenerationSettingsSection.tsx), [`ArenaControls.tsx`](../frontend/src/components/center-pane/ArenaControls.tsx), [`BatchRunnerPanel.tsx`](../frontend/src/components/center-pane/BatchRunnerPanel.tsx)

---

## 1. Overview & Baseline-First Principle

ChunkMe exposes four configurable stages so users and AI agents can isolate **exactly one variable** per A/B trial and empirically verify its effect:

1. **Stage 1 — Ingestion & Chunking (`ChunkingConfig`)**: How a document is segmented into indexed passages and embedded into 768-dim vectors.
2. **Stage 2 — Retrieval, Fusion, Hydration & Reranking (`SidePipelineConfig` / `RetrieveRequest`)**: How candidate chunks are fetched (`pgvector` HNSW + PostgreSQL `tsvector` GIN), fused via Reciprocal Rank Fusion (RRF), optionally expanded to parent passages, scored by FlashRank ONNX, and capped by token budget.
3. **Stage 3 — Prompt Assembly & Generation (`SidePipelineConfig`)**: How selected chunks are ordered, formatted, cited, and passed to the LLM.
4. **Stage 4 — Arena Modes, Presets, Evaluation & Batch Runner**: How trials are paired (`model_comparison`, `strategy_comparison`, `ablation`), judged, and executed across multi-query suites.

### Clean Baseline Anchors
To evaluate any enhancement honestly against zero-magic defaults, ChunkMe provides two 1-click **Clean Baseline** presets:
- **Chunking Clean Baseline** (`CLEAN_BASELINE_CHUNKING_CONFIG` in [HitlApprovalCard.tsx](../frontend/src/components/left-pane/HitlApprovalCard.tsx)):
  `strategy="recursive"`, `chunk_size=512`, `chunk_overlap=64`, `separators=["\n\n", "\n", ". ", " ", ""]`, `contextual_prefix=false`, `embedding_provider="gemini"`, `strip_headers_footers=false`, `normalize_dot_leaders=false`, `table_format="markdown"`, `include_figures=false`.
- **Pipeline Clean Baseline** (`createCleanBaselineSideConfig()` in [pipelineConfig.ts](../frontend/src/utils/pipelineConfig.ts)):
  Starts from `DEFAULT_SIDE_PIPELINE_CONFIG` with:
  - `use_reranker = false`
  - `hydrate_parents = false`
  - `include_metadata_headers = false`
  - `use_custom_instructions = false`
  - `custom_instructions = null`
  - `fts_mode = "strict_only"`
  - `fts_length_norm = false`

---

## 2. Stage 1: Ingestion & Chunking (`ChunkingConfig`)

### Document Upload Constraints
- **Supported formats:** `.pdf` (digital PDFs via `pymupdf` / `pymupdf4llm`), `.md`, `.txt`
- **Size & page caps:** `max_upload_bytes = 10 MB` (`10 * 1024 * 1024`), `max_pdf_pages = 250`

### Shared Chunking Fields (All Strategies)

| API Field | UI Label | Type / Values | Default | Effect & Notes |
| :--- | :--- | :--- | :--- | :--- |
| `strategy` | Chunking Strategy | `"recursive"` \| `"parent_child"` \| `"semantic"` \| `"markdown"` | `"recursive"` *(Clean Baseline)* | Discriminator selecting the chunker implementation. |
| `contextual_prefix` | Contextual Prefix | `boolean` | `false` | When `true`, prepends `[Document \| Section]` metadata context to each passage before embedding/indexing. |
| `embedding_provider` | Embedding Model | `"gemini"` \| `"openrouter"` | `"gemini"` | Selects 768-dim embedding model: **Gemini** (`gemini-embedding-001`) or **OpenRouter** (`openai/text-embedding-3-small`). |
| `strip_headers_footers` | Strip Headers & Footers | `boolean` | `false` | *(PDFs with detected repeating margins)* Indexes the spatially cleaned `cleaned_raw_text` instead of raw text. Baseline default (`false`) is omitted from `compute_config_hash()`. |
| `normalize_dot_leaders` | Normalize Dot Leaders | `boolean` | `false` | Collapses PDF table-of-contents / statistical dot-leader runs into `" \| "` at index time without mutating stored raw text. Omitted from `compute_config_hash()` when `false`. |
| `table_format` | Compress Tables (Key-Value) | `"markdown"` \| `"key_value"` | `"markdown"` | When `"key_value"`, stitches page-split Markdown pipe tables, flattens two-row headers, serializes rows as `Table: <caption/section>\n- Col: Val`, splits strictly on row boundaries, and falls back to raw Markdown (`RejectedTableFallback`) when validation fails (retaining `raw_table_markdown` in metadata). Omitted from `compute_config_hash()` when `"markdown"`. |
| `include_figures` | Index Figures (Vision AI) | `boolean` | `false` | *(PDFs with detected raster/vector diagrams)* Lazily captions extracted figures via `vision_primary_model` (Gemini) with `vision_fallback_model` (OpenRouter), caches captions by image SHA-256 across Redis & PostgreSQL, tags figure chunks, and renders clickable previews in `ChunksInspector`. Omitted from `compute_config_hash()` when `false`. |

---

### Strategy 1: `recursive` — Recursive (Token-Bounded)

| API Field | UI Label | Type & Constraints | Default | Effect & Trade-offs |
| :--- | :--- | :--- | :--- | :--- |
| `chunk_size` | Chunk Size (tokens) | `int`, `32..8192` | `512` | Max token size per passage. Smaller = surgical fact lookup; larger = broader context. |
| `chunk_overlap` | Overlap (tokens) | `int`, `0..4096` (`< chunk_size`) | `64` | Tokens repeated between adjacent chunks to avoid cutting claims across boundaries. |
| `separators` *(Advanced)* | Separators (JSON array) | `list[str]`, non-empty | `["\n\n", "\n", ". ", " ", ""]` | Ordered hierarchy of split boundaries tried from coarsest to finest. |

---

### Strategy 2: `parent_child` — Parent-Child Hydration

Indexes crisp `child` snippets for high-precision search while storing larger `parent` passages for optional context hydration.

| API Field | UI Label | Type & Constraints | Default | Effect & Trade-offs |
| :--- | :--- | :--- | :--- | :--- |
| `parent_chunk_size` | Parent Size | `int`, `64..16384` | `1200` | Token size of the parent passage delivered to the LLM when `hydrate_parents=true`. |
| `parent_overlap` | Parent Overlap | `int`, `0..4096` (`< parent_chunk_size`) | `0` | Tokens repeated between neighboring parent passages. |
| `child_chunk_size` | Child Size | `int`, `32..4096` (`< parent_chunk_size`) | `256` | Token size of indexed child snippets searched by dense/sparse retrieval. |
| `child_overlap` | Child Overlap | `int`, `0..2048` (`< child_chunk_size`) | `32` | Tokens repeated between neighboring child snippets inside the same parent. |

---

### Strategy 3: `semantic` — Semantic Breakpoints

Splits text where adjacent embedding cosine distances exceed a quantile threshold.

| API Field | UI Label | Type & Constraints | Default | Auto-Fallback & Effect |
| :--- | :--- | :--- | :--- | :--- |
| `breakpoint_threshold` | Breakpoint | `float`, `0.10..0.99` | `0.75` | Cosine distance quantile (`np.quantile`) required to start a new chunk. Higher = fewer, larger passages. |
| `min_chunk_size` | Min Size | `int`, `16..4096` | `128` | Undersized groups below this token threshold are merged forward (or into the prior group at tail). |
| `max_chunk_size` | Max Size | `int \| null`, `64..8192` (`>= min_chunk_size`) | `null` | Optional upper token cap. Oversized semantic groups are recursively sub-split. |
| `probe_window_threshold` *(Advanced)* | Probe Threshold | `int \| null`, `0..10000` | `null` | Sentence count above which adjacent sentences coalesce into probe windows before embedding. `null` -> `80`; `0` -> embed every sentence individually. |
| `probe_window_tokens` *(Advanced)* | Probe Tokens | `int \| null`, `16..512` | `null` | Target token size per probe window when coalescing is active. `null` -> `max(48, min(96, min_chunk_size // 2))`. |
| `chunk_overlap` *(Advanced)* | Split Overlap | `int \| null`, `0..4096` (`< max_chunk_size`) | `null` | Token overlap when an oversized chunk is split by `max_chunk_size`. Disabled in UI if `max_chunk_size=null`. `null` -> `min(64, max_chunk_size // 8)`; `0` = no overlap. |

---

### Strategy 4: `markdown` — Markdown Header Hierarchy

Splits along ATX headings while tracking `section_path` breadcrumbs and avoiding orphan header-only chunks.

| API Field | UI Label | Type & Constraints | Default | Auto-Fallback & Effect |
| :--- | :--- | :--- | :--- | :--- |
| `headers_to_split_on` | Split on Headers | non-empty subset of `["#", "##", "###", "####", "#####", "######"]` | `["#", "##", "###"]` | ATX heading levels that start a new section boundary (deduplicated). |
| `max_chunk_size` | Max Chunk Size | `int`, `64..8192` | `800` | Sections exceeding this token count are recursively sub-split. |
| `strip_headers` | Strip headers | `bool` | `false` | Removes heading lines from chunk body text (section path still retained in metadata). Forces `repeat_section_header=false`. |
| `repeat_section_header` *(Advanced)* | Repeat Section Header | `bool` | `false` | Prepends `[section_path]\n` to continuation sub-chunks when an oversized section splits (requires `strip_headers=false`). |
| `chunk_overlap` *(Advanced)* | Sub-split Overlap (tokens) | `int \| null`, `0..4096` (`< max_chunk_size`) | `null` | Sub-split token overlap when a section exceeds `max_chunk_size`. `null` -> `min(64, max_chunk_size // 8)`; `0` = no overlap. |

### Canonical `config_hash` Deduplication
Every index is deduplicated per `(document_id, config_hash)` via SHA-256 over canonical JSON (`compute_config_hash()`):
- Default-off / omitted-when-default fields (`embedding_provider="gemini"`, `strip_headers_footers=false`, `normalize_dot_leaders=false`, `table_format="markdown"`, `include_figures=false`, `markdown.repeat_section_header=false`, `markdown.chunk_overlap=null`, `semantic.probe_window_threshold=null`, `semantic.probe_window_tokens=null`, `semantic.chunk_overlap=null`) are stripped before hashing so upgrading or inspecting defaults preserves backwards-compatible hashes.
- Mutable index display names (`name`, max `120` chars via `PATCH /api/v1/indexes/{id}`) are **excluded** from `config_hash` so renaming a strategy never triggers re-indexing.

---

## 3. Stage 2: Retrieval, Fusion, Hydration & Reranking (`SidePipelineConfig` / `RetrieveRequest`)

### Core Retrieval Controls

| API Field | UI Label | Type & Constraints | Default | Clean Baseline | Effect & Trade-offs |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `retrieval_mode` | Search Mode | `"hybrid_rrf"` \| `"dense_only"` \| `"sparse_only"` | `"hybrid_rrf"` | `"hybrid_rrf"` | `hybrid_rrf` fuses vector similarity + keyword FTS via RRF; `dense_only` uses embeddings only; `sparse_only` uses PostgreSQL FTS only. |
| `top_k` | Top-K | `int`, `1..25` | `5` | `5` | Maximum passages passed to the LLM (subject to `max_context_tokens` if set). |
| `max_context_tokens` | Max Context Tokens | `int \| null`, `64..128000` | `null` | `null` | Optional token budget across retrieved chunks; enables equal-volume comparisons across different chunk sizes. **Top-1 chunk (`idx == 0`) is always kept** even if it exceeds the budget; dropped passages appear in `near_miss_chunks`. |
| `use_reranker` | Rerank Passages | `bool` | `true` | `false` | Re-scores candidates using the selected `reranker_model` (default `ms-marco-MiniLM-L-12-v2`, `max_length=512`, `timeout=8.0s`). |
| `reranker_model` | Reranker Model | `RerankerModel \| null` | `null` (`ms-marco-MiniLM-L-12-v2`) | `null` | **Requires `use_reranker=true`.** Selects a lazy-loaded local FlashRank ONNX model (`ms-marco-MiniLM-L-12-v2`, `ms-marco-TinyBERT-L-2-v2`, `ce-esci-MiniLM-L12-v2`, `ms-marco-MultiBERT-L-12`) or table-aware `llm_listwise`. |
| `llm_reranker_model` | Reranker LLM | `str \| null` (`MODEL_CATALOG`) | `null` (`gemini-3.5-flash-lite`) | `null` | **Requires `use_reranker=true` and `reranker_model="llm_listwise"`.** Overrides the catalog LLM used for listwise reranking (`Settings.llm_reranker_model` when `null`). |
| `hydrate_parents` | Parent Hydration | `bool` | `true` | `false` | **Parent-Child only:** Expands matched child snippets to their full parent passage before prompt assembly. |
| `rerank_target` | Rerank Target | `"child"` \| `"parent"` | `"child"` | `"child"` | **Requires Parent-Child + `use_reranker=true` + `hydrate_parents=true`:** `child` scores concise snippets before hydrating parents; `parent` hydrates first and scores full parent passages. |

---

### Advanced Search Tuning Controls

| API Field | UI Label | Type & Constraints | Default | Clean Baseline | Auto-Fallback & Applicability |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `rrf_k` | RRF k | `int`, `1..1000` | `60` | `60` | **Hybrid RRF only.** Smoothing constant `k` in `weight / (k + rank)`. Lower values amplify top-1 hits. |
| `dense_weight` | Dense Wt | `float`, `0.0..10.0` | `1.0` | `1.0` | **Hybrid RRF only.** Multiplier for vector ranking contribution in RRF fusion. |
| `sparse_weight` | Sparse Wt | `float`, `0.0..10.0` | `1.0` | `1.0` | **Hybrid RRF only.** Multiplier for keyword FTS ranking contribution in RRF fusion. |
| `candidate_multiplier` | Pool Multiplier | `int \| null`, `1..20` | `null` | `null` | `null` -> `4` (`Settings.retrieval_candidate_multiplier`). Multiplies `top_k` for first-stage DB fetch. |
| `min_candidates` | Min Candidates | `int \| null`, `5..200` | `null` | `null` | `null` -> `30` (`Settings.retrieval_min_candidates`). Floor for first-stage DB fetch: `candidate_k = max(top_k * eff_mult, eff_min)`. |
| `rerank_pool_size` | Rerank Pool | `int \| null`, `1..200` | `null` | `null` | **Requires `use_reranker=true`.** Caps candidates sent to FlashRank. `null` -> `max(top_k * 3, 20)` (`retrieval_rerank_pool_multiplier=3`, `retrieval_min_rerank_pool=20`). |
| `fts_mode` | Keyword Mode | `"strict_with_or_fallback"` \| `"strict_only"` \| `"always_or"` | `"strict_with_or_fallback"` | `"strict_only"` | **Hybrid RRF / Sparse Only.** `strict_only` requires all query terms (pure PG FTS baseline); `strict_with_or_fallback` widens empty strict hits to relaxed `OR`; `always_or` matches any query term. |
| `fts_length_norm` | Length Norm | `bool` | `false` | `false` | **Hybrid RRF / Sparse Only.** Normalizes `ts_rank_cd` by document length so long chunks do not dominate solely due to length. |
| `parent_score_aggregation` | Parent Aggregation | `"max"` \| `"sum"` \| `"rrf_bonus"` | `"max"` | `"max"` | **Parent-Child + `hydrate_parents=true` only.** Controls how multiple matched child chunks for the same parent combine: `max` keeps the strongest child (MaxP); `rrf_bonus` adds a damped reciprocal-rank boost for extra child hits (`+0.5 / (rrf_k + rank)` pre-rerank, `+score / (5 + rank)` post-rerank); `sum` sums all matched child scores (SumP). Multi-hit counts are reported on `RetrievedChunk.matched_child_count`. |

### Curated Reranker Catalog (`RerankerModel`, Milestone 16)

- **Local FlashRank ONNX Registry (`RerankerRegistry`)**: Extra ONNX models load lazily on first request inside a thread-safe LRU cache capped by `FLASHRANK_MAX_LOADED_MODELS=2` (`1..5`); only `FLASHRANK_MODEL_NAME` is pre-warmed at startup. Heavy ~4 GB GGUF models (e.g., `rank_zephyr_7b_v1_full`) are explicitly excluded.
- **Table-Aware LLM Listwise (`llm_listwise`)**: Uses `LLM_RERANKER_MODEL` (default `gemini-3.5-flash-lite`), `LLM_RERANKER_MAX_CANDIDATE_TOKENS=1500`, `LLM_RERANKER_TIMEOUT_SECONDS=15.0`, `asyncio.Semaphore`, `<untrusted_context>` isolation, `DailyBudgetTracker` reserve/reconcile accounting, Langfuse generation spans, and automatic RRF fallback on timeout/error.

| Reranker ID | UI Label | Backend | Passage Cap | Best For & Trade-offs |
| :--- | :--- | :--- | :---: | :--- |
| `ms-marco-MiniLM-L-12-v2` | MiniLM-L12 (Fast Default) | Local ONNX (~34 MB) | `512` tok | Fast default prose cross-encoder; pre-baked in Docker. |
| `ms-marco-TinyBERT-L-2-v2` | TinyBERT-L2 (Ultra-Fast) | Local ONNX (~4 MB) | `512` tok | Ultra-low-latency ONNX baseline. |
| `ce-esci-MiniLM-L12-v2` | ESCI-MiniLM (Structured) | Local ONNX | `512` tok | Trained on structured attribute & product matching. |
| `ms-marco-MultiBERT-L-12` | MultiBERT (Multilingual) | Local ONNX | `512` tok | Multilingual ONNX cross-encoder for non-English documents. |
| `llm_listwise` | LLM Listwise (Table-Aware) | `LLMProvider` (`gemini-3.5-flash-lite`) | `1500` tok | Eliminates 512-token truncation and prose-only bias on dense PDF tables; incurs AI spend. |

### Applicability Matrix

| Setting | `hybrid_rrf` | `dense_only` | `sparse_only` | Non-`parent_child` Index | `parent_child` Index |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `rrf_k`, `dense_weight`, `sparse_weight` | Active | Ignored | Ignored | Active (if Hybrid) | Active (if Hybrid) |
| `fts_mode`, `fts_length_norm` | Active | Ignored | Active | Active (if Sparse/Hybrid) | Active (if Sparse/Hybrid) |
| `hydrate_parents` | Active (if PC) | Active (if PC) | Active (if PC) | Ignored | Active |
| `rerank_target` | Active* | Active* | Active* | Ignored | Active* |
| `parent_score_aggregation` | Active† | Active† | Active† | Ignored | Active† |

*\*`rerank_target` requires `use_reranker=true` and `hydrate_parents=true`.*
*†`parent_score_aggregation` requires `hydrate_parents=true` on a `parent_child` index.*

---

## 4. Stage 3: Prompt Assembly, Generation & Model Catalog

### Prompt & Generation Controls (`SidePipelineConfig`)

| API Field | UI Label | Type & Constraints | Default | Clean Baseline | Effect & Trade-offs |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `context_order` | Context Order | `"relevance"` \| `"document_order"` \| `"lost_in_middle"` | `"relevance"` | `"relevance"` | `relevance`: rank order (`1..N`); `document_order`: sorted by `(page_number, chunk_index)` for narrative continuity; `lost_in_middle`: places strongest chunks at start & end (`[0::2]` + `reversed([1::2])`). |
| `strict_citations` | Strict Citations | `bool` | `true` | `true` | `true`: instructs the model to ground every claim with `[1]` inline citations. `false` on either side switches the Live Judge rubric to `no_citations` (**55% Faithfulness / 45% Answer Relevancy** instead of **45% / 35% / 20% Citation Accuracy**). |
| `include_metadata_headers` | Metadata Headers | `bool` | `true` | `false` | Prepends page number and section breadcrumb headers above each passage in the prompt. |
| `use_custom_instructions` | Doc Rules (Instructions) | `bool` | `true` | `false` | Enables persistent document-level custom instructions (or the per-side override below) for both generation and Judge compliance grading (`instruction_violations`). Quick-toggleable in `ArenaControls`. |
| `custom_instructions` | Side A / B Prompt Override | `string \| null` (`max 2000 chars`) | `null` | `null` | Optional per-side prompt override in Pipeline Ablation mode; when blank, inherits the document-level rule stored via `PATCH /api/v1/documents/{id}/instructions`. |
| `temperature` | Temperature | `float`, `0.0..1.5` | `0.2` | `0.2` | Generation randomness. Disabled in UI when the selected model has `supports_temperature=false`. |
| `max_tokens` | Max Tokens | `int`, `64..8192` | `2048` | `2048` | Maximum output tokens generated by the LLM per side. |

### Curated Model Catalog (`MODEL_CATALOG`)

Models allowed for `model_a`, `model_b`, and `judge_model` ([catalog.py](../src/chunk_me/services/llm/catalog.py)):

| Model ID | Display Label | Provider | Input $/1M | Output $/1M | Context Window | `supports_temperature` |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| `gemini-3.5-flash-lite` | Gemini 3.5 Flash-Lite | `gemini` | `$0.10` | `$0.40` | `1,000,000` | `true` |
| `gemini-3.5-flash` | Gemini 3.5 Flash | `gemini` | `$0.30` | `$2.50` | `1,000,000` | `true` |
| `gemini-3.8-flash` | Gemini 3.8 Flash | `gemini` | `$0.50` | `$3.00` | `1,000,000` | `true` |
| `anthropic/claude-haiku-5.5` | Claude Haiku 5.5 | `openrouter` | `$0.10` | `$0.50` | `1,000,000` | `false` |
| `openai/gpt-4.1-mini` | GPT-4.1 Mini | `openrouter` | `$0.40` | `$1.60` | `1,047,576` | `true` |
| `openai/gpt-5-mini` | GPT-5 Mini | `openrouter` | `$0.25` | `$2.00` | `400,000` | `false` |
| `deepseek/deepseek-v4.1-flash` | DeepSeek V4.1 Flash | `openrouter` | `$0.05` | `$0.48` | `1,048,576` | `true` |
| `deepseek/deepseek-v3.2` | DeepSeek V3.2 | `openrouter` | `$0.26` | `$0.38` | `163,840` | `true` |
| `qwen/qwen3.7-flash` | Qwen 3.7 Flash | `openrouter` | `$0.03` | `$0.13` | `1,000,000` | `true` |
| `z-ai/glm-5.3-flash` | GLM 5.3 Flash | `openrouter` | `$0.042` | `$0.184` | `1,048,576` | `true` |

*Default Profiler & Judge model (`Settings`): `gemini-3.5-flash-lite` (when `judge_model` is omitted).*

---

## 5. Stage 4: Arena Modes, Presets, Evaluation & Batch Runner

### Arena Comparison Modes (`ArenaMode`)

| Mode (`ArenaStreamRequest.mode`) | UI Label | Varied Variable | Held Constant | Validation Rules |
| :--- | :--- | :--- | :--- | :--- |
| `model_comparison` | Model A vs B | `model_a` vs `model_b` | `index_a_id`, `config_a == config_b` | Requires valid `model_b`; `index_b_id` forced `null`; differing `config_a != config_b` rejected. |
| `strategy_comparison` | Strategy A vs B | `index_a_id` vs `index_b_id` | `model_a == model_b`, `config_a == config_b` | Requires `index_b_id != index_a_id`; `model_b` must match `model_a`; differing configs rejected. |
| `ablation` | Pipeline Ablation | `config_a` vs `config_b` | `index_a_id == index_b_id`, `model_a == model_b` | Shared index & shared model; retrieval runs twice only if `config_a.retrieval_key() != config_b.retrieval_key()`. |

### Configure A / B Quick Actions & Reusable Saved Config Presets
- **Drawer Quick Actions (`PipelineConfigDrawer.tsx`):** `Clean Baseline` (applies `createCleanBaselineSideConfig()` to Side A, or both sides in `ablation`), `Reset Defaults` (restores `DEFAULT_SIDE_PIPELINE_CONFIG`), `Copy A → B` (`ablation` only), and `Swap A ↔ B` (swaps models in `model_comparison`, indexes in `strategy_comparison`, or pipeline configs in `ablation`).
- **Reusable Saved `ConfigPreset` CRUD (`PresetBar.tsx` / `ManagePresetsModal.tsx`):** Backed by `/api/v1/presets` (`GET`, `POST`, `PATCH /{id}`, `DELETE /{id}`), supporting document-agnostic **`chunking`** and **`pipeline`** presets. Guest/demo sessions create private presets scoped to their session; `admin` sessions can publish **Public / Global** presets visible to all sessions.

### Live Evaluation, Synthetic Questions & Batch Runner Controls

| Feature / Parameter | Type & Constraints | Default | Behavior |
| :--- | :--- | :--- | :--- |
| `run_eval` (`Run AI Judge`) | `bool` | `true` | When `false`, skips LLM-as-a-Judge after streaming for fast latency-only benchmarking (`eval_result` stays `null`). |
| `expect_abstention` *(Abstention Probe)* | `bool` | `false` | Tags unanswerable queries to use `rubric="abstention"`: two faithful refusals tie at `Abstention Accuracy = 1.0`, hallucinations are capped/penalized, and `BatchScorecard` / `/results` report **Abstention Pass Rate** separately from answerable verdicts. |
| `custom_instructions` *(Request Override)* | `string \| null` (`max 2000 chars`) | `null` | Top-level `ArenaStreamRequest` override for document custom instructions; graded in `_SingleSideJudgeOutput.instruction_violations` (factual grounding always takes precedence over conflicting rules). |
| `judge_model` | `string \| null` (from `MODEL_CATALOG`) | `gemini-3.5-flash-lite` | Grades Side A and Side B independently in parallel across `standard` (`0.45*F + 0.35*R + 0.20*C`), `no_citations` (`0.55*F + 0.45*R`), or `abstention` rubrics. |
| `batch_id`, `batch_index`, `batch_size` | `str \| null`, `int \| null`, `int \| null` | `null` | Groups persisted `ArenaRun` rows into collapsible **Batch Group containers** in the Arena history feed. |
| `force_refresh` *(Suggest Questions)* | `bool` | `false` | Regenerates 5 stratified test questions (`24h` Redis cache when `false`). |
| Batch Queue (`MAX_BATCH_QUERIES`) | `1..10` items | — | Accepts manual lines (supports trailing `[abstention]` tag), AI suggestions (auto-tags `abstention_probe`), per-query Abstention toggles, or imported `.json` (`[{ "query": "...", "filename"?: "...", "expected_facts"?: ["..."], "expect_abstention"?: true, "category"?: "abstention_probe" }]`). |
| Batch Pacing (`pacingSeconds`) | `0 \| 3 \| 6` seconds | — | Cooldown delay between sequential batch queries to stay within provider RPM limits. |
| **Save / Publish Report** | `POST /api/v1/results` | — | Persists completed Batch Runner runs, telemetry, failure taxonomy, and Markdown conclusions as a shareable `/results/{id}` or `/results/{slug}` report. |

### 5 Synthetic Question Categories (`QuestionCategory`)
1. `fact_lookup` — Direct single-fact or exact value/identifier extraction.
2. `multi_chunk_synthesis` — Requires combining evidence from multiple sections or pages.
3. `tail_retrieval` — Targets late-document / appendix / dense code or table details.
4. `comparison` — Contrasts two methods, parameters, or sections within the document.
5. `abstention_probe` — Unanswerable or out-of-scope query designed to test grounding & hallucination resistance.

---

## 6. AI Agent Experimentation Playbook

Use this section when designing controlled RAG hypotheses, writing synthetic test questions, and verifying outcomes in Arena or Batch runs.

### Experimentation Rules
1. **Anchor on Clean Baseline first:** Run a baseline pass (`Clean Baseline` chunking + `Clean Baseline` pipeline) before enabling `contextual_prefix`, `use_reranker`, `hydrate_parents`, or `strict_with_or_fallback`, so every gain or regression is measurable.
2. **Change one axis per trial:**
   - Comparing LLMs -> `model_comparison` (identical index & pipeline config).
   - Comparing chunking parameters/strategies -> `strategy_comparison` (identical model & pipeline config; set `max_context_tokens` when comparing different `chunk_size`s to isolate chunk quality from total context volume).
   - Comparing retrieval/prompt knobs -> `ablation` (identical model & index).
3. **Inspect `near_miss_chunks` and `RetrievalTelemetry` alongside Judge scores:** A wrong answer may be a *retrieval miss* (`sparse_candidates == 0`, relevant chunk stuck in `near_miss_chunks` with `rerank_cutoff` or `token_budget`), not an LLM failure.
4. **Split answerable vs. abstention evaluations:** Always tag unanswerable `abstention_probe` queries with `expect_abstention=true` so faithful refusals are scored on **Abstention Pass Rate** without distorting answerable win/tie counts or mean relevancy.

### Hypothesis -> Config -> Question -> Signal Matrix

| Hypothesis to Test | Mode & Config Setup (Side A vs Side B) | Best Question Design | Signals & Metrics to Inspect |
| :--- | :--- | :--- | :--- |
| **H1: Exact identifiers/codes fail in pure dense search** | `ablation`: `retrieval_mode="hybrid_rrf"` vs `"dense_only"` | `fact_lookup` with exact function names, error codes, acronyms, or numeric constants. | `sparse_candidates`, `fused_candidates`, rank in `chunks` vs `near_miss_chunks`, `Expected Facts %`. |
| **H2: Strict FTS misses natural-language phrasing** | `ablation`: `fts_mode="strict_with_or_fallback"` (or `"always_or"`) vs `"strict_only"` with `sparse_only` or `hybrid_rrf` | Verbose `multi_chunk_synthesis` or conversational `fact_lookup` containing synonyms/extra words. | `sparse_candidates` (often `0` under `strict_only`), `answer_relevancy`, `faithfulness`. |
| **H3: FlashRank improves top-K precision within latency budget** | `ablation`: `use_reranker=true` vs `false` | `tail_retrieval` or `comparison` where keywords appear across many sections. | `rerank_ms`, `rerank_candidates`, `rerank_timed_out`, `raw_rank` -> `final_rank` shifts, `faithfulness`. |
| **H4: Expanding `rerank_pool_size` rescues buried relevant chunks** | `ablation`: `rerank_pool_size=60` (with `candidate_multiplier=6`, `min_candidates=60`) vs `null` (auto) | `tail_retrieval` or `multi_chunk_synthesis` with high vocabulary overlap across the doc. | `fused_candidates`, `rerank_candidates`, whether target chunk moves from `near_miss_chunks` into `chunks`. |
| **H5: Parent hydration prevents fragmented answers** | `ablation` on `parent_child` index: `hydrate_parents=true` vs `false` | `multi_chunk_synthesis` or procedural how-to needing surrounding step/code context. | `hydrated_candidates`, `context_tokens`, `answer_relevancy`, `missing_details` in Judge notes. |
| **H6: Reranking children vs parents changes precision** | `ablation` on `parent_child` index (`use_reranker=true`, `hydrate_parents=true`): `rerank_target="child"` vs `"parent"` | Focused `fact_lookup` inside long sections vs broad `comparison`. | `rerank_ms`, `rerank_score` spread, `context_tokens`, `winner`. |
| **H7: Breadcrumb context (`contextual_prefix` / `repeat_section_header`) disambiguates lookalike tables/sections** | `strategy_comparison`: `markdown` (`repeat_section_header=true`) or `contextual_prefix=true` vs baseline index | `comparison` across repeated subsections (e.g., "v1 Limits" vs "v2 Limits"). | `chunks[].section_path`, `faithfulness` (confusion between sections), `citation_accuracy`. |
| **H8: Chunking strategy matches document anatomy under equal token budget** | `strategy_comparison`: e.g., `semantic` vs `recursive` vs `markdown` with `max_context_tokens=2048` | Mixed 5-category batch (`fact_lookup`, `multi_chunk_synthesis`, `tail_retrieval`, `comparison`, `abstention_probe`). | `context_tokens` parity, `Batch Summary Scorecard` (`Expected Facts %`, avg `faithfulness` / `relevancy`), `total_ms`. |
| **H9: Context ordering mitigates "Lost in the Middle"** | `ablation`: `context_order="relevance"` vs `"document_order"` vs `"lost_in_middle"` with `top_k=10..15` | `multi_chunk_synthesis` requiring facts from ranks 3–7. | `faithfulness`, `answer_relevancy`, `missing_details` / `unsupported_claims`. |
| **H10: Strict citations reduce hallucinations (or hurt fluency)** | `ablation`: `strict_citations=true` vs `false` | `abstention_probe` + `multi_chunk_synthesis`. | `citation_check` (`invalid_indices`, `syntax_accuracy`), `faithfulness` under `no_citations` rubric. |
| **H11: Multi-child parent aggregation boosts `multi_chunk_synthesis` (MaxP vs RRF Bonus vs SumP)** | `ablation` on `parent_child` index (`hydrate_parents=true`): `parent_score_aggregation="rrf_bonus"` (or `"sum"`) vs `"max"` *(optionally with `rerank_pool_size=40`)* | `multi_chunk_synthesis` spanning multiple steps/details inside a long section vs `fact_lookup` (to check for overlap/length inflation). | `chunks[].matched_child_count`, `rerank_score` / `rrf_score` rank shifts, `answer_relevancy`, `missing_details` in Judge notes. |
| **H12: Table-aware reranking rescues dense PDF tables penalized by MiniLM** | `ablation`: `reranker_model=null` (`ms-marco-MiniLM-L-12-v2`) vs `"llm_listwise"` | `fact_lookup` or `comparison` targeting numeric/Markdown tables or passages exceeding 512 tokens. | `telemetry.reranker_model`, `rerank_ms`, rank shifts between `chunks` and `near_miss_chunks`, `Expected Facts %`, `answer_relevancy`. |
| **H13: PDF spatial cleanup, dot-leader normalization & KV tables improve dense statistical manuals (`M14`)** | `strategy_comparison`: `strip_headers_footers=true`, `normalize_dot_leaders=true`, and/or `table_format="key_value"` vs clean baseline index | `fact_lookup` / `comparison` targeting multi-page tables, dot-leader TOCs, or noisy running headers/footers. | `chunks[].metadata_json` (check `raw_table_markdown` & fallback logs), `sparse_candidates`, `faithfulness`, `Expected Facts %`. |
| **H14: Vision AI figure captioning unlocks schematic/diagram answers (`M15`)** | `strategy_comparison` on a figure-bearing PDF: `include_figures=true` vs `false` | `fact_lookup` or `tail_retrieval` asking about wiring, pinouts, charts, or labeled diagrams. | Figure-tagged chunks in `ChunksInspector`, clickable thumbnail previews, `answer_relevancy`, `faithfulness`, indexing cost. |
| **H15: Document custom instructions shape domain formatting without hurting grounding (`M9`)** | `ablation`: `use_custom_instructions=true` (or divergent Side A vs B `custom_instructions`) vs `use_custom_instructions=false` | Domain-specific synthesis queries + `abstention_probe` (to ensure rules do not induce fabrication). | `instruction_violations` in Judge output, `faithfulness`, `answer_relevancy`, `All / Baseline / Prompted` filter in `SessionBenchmarks`. |

---

### Machine-Readable Payload Templates

#### 1. Chunking Config (`POST /api/v1/documents/{document_id}/indexes`)
```json
{
  "strategy": "semantic",
  "breakpoint_threshold": 0.75,
  "min_chunk_size": 128,
  "max_chunk_size": 1024,
  "probe_window_threshold": 80,
  "probe_window_tokens": 64,
  "chunk_overlap": 64,
  "contextual_prefix": false,
  "embedding_provider": "gemini",
  "strip_headers_footers": false,
  "normalize_dot_leaders": false,
  "table_format": "markdown",
  "include_figures": false
}
```

#### 2. Arena Ablation Request (`POST /api/v1/arena/stream`)
```json
{
  "document_id": "00000000-0000-0000-0000-000000000000",
  "mode": "ablation",
  "query": "How does the retry backoff handle HTTP 429 responses?",
  "index_a_id": "00000000-0000-0000-0000-000000000001",
  "model_a": "gemini-3.5-flash-lite",
  "judge_model": "gemini-3.5-flash-lite",
  "run_eval": true,
  "config_a": {
    "retrieval_mode": "hybrid_rrf",
    "use_reranker": false,
    "reranker_model": null,
    "llm_reranker_model": null,
    "top_k": 5,
    "max_context_tokens": null,
    "hydrate_parents": false,
    "rerank_target": "child",
    "parent_score_aggregation": "max",
    "rrf_k": 60,
    "dense_weight": 1.0,
    "sparse_weight": 1.0,
    "fts_mode": "strict_only",
    "fts_length_norm": false,
    "candidate_multiplier": null,
    "min_candidates": null,
    "rerank_pool_size": null,
    "strict_citations": true,
    "context_order": "relevance",
    "include_metadata_headers": false,
    "use_custom_instructions": false,
    "custom_instructions": null,
    "temperature": 0.2,
    "max_tokens": 2048
  },
  "config_b": {
    "retrieval_mode": "hybrid_rrf",
    "use_reranker": true,
    "reranker_model": null,
    "llm_reranker_model": null,
    "top_k": 5,
    "max_context_tokens": null,
    "hydrate_parents": true,
    "rerank_target": "child",
    "parent_score_aggregation": "max",
    "rrf_k": 60,
    "dense_weight": 1.0,
    "sparse_weight": 1.0,
    "fts_mode": "strict_with_or_fallback",
    "fts_length_norm": false,
    "candidate_multiplier": null,
    "min_candidates": null,
    "rerank_pool_size": null,
    "strict_citations": true,
    "context_order": "relevance",
    "include_metadata_headers": true,
    "use_custom_instructions": true,
    "custom_instructions": null,
    "temperature": 0.2,
    "max_tokens": 2048
  }
}
```

#### 3. Batch Runner Import Case (`.json`)
```json
[
  {
    "query": "What is the default FlashRank timeout in seconds?",
    "filename": "SPEC.md",
    "expected_facts": ["8.0", "ms-marco-MiniLM-L-12-v2"]
  }
]
```

> **Automated CLI Experiments:** For multi-batch, resumable, budget-capped (`--max-usd`) runs that publish directly to `/results/{slug}`, copy [`experiments/_template/`](../experiments/_template/README.md) and execute via [`scripts/rag_bench.py`](../scripts/rag_bench.py) (or use the `.agents/skills/rag-design` and `.agents/skills/rag-run` skills).
