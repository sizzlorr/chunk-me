← [Master Plan](../PLAN.md) · [Prev: M12](milestone-12-chunk-highlighting.md) · [Next: M14](milestone-14-spatial-pdf-tables.md)

# Milestone 13: Profiler Agent Audit, Calibration & Risk-Aware HITL Hardening

### Goal & Scope
Audit, calibrate, and harden the LangGraph **Profiler Agent** (`extract_features -> recommend_config -> interrupt(approval)`) so structural analysis, strategy selection, parameter bounds, and confidence scoring remain reliable on complex, multi-section technical PDFs (strictly upload-time — no new re-profile endpoint or extra LangGraph checkpoint transitions).

- **Real-World Trigger Case:** Uploading a 54-page hardware/MicroPython SDK (`RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf`) containing multi-page Python & PIO code listings (`sh1106.py`, `neopixel_ring.py`), register tables, and callout notes caused the Profiler Agent to recommend `Semantic Breakpoints` (`breakpoint=0.8`, `min_size=100`, `max_size=No cap`) at **95% confidence**.
- **Verified Root Causes in Current Codebase:**
  1. **Silent `max_chunk_size` drop on `SemanticConfig`:** In `src/chunk_me/agents/profiler.py`, `_ProfilerLLMOutput` defines `max_chunk_size`, yet `_llm_output_to_recommendation` constructs `SemanticConfig(breakpoint_threshold=..., min_chunk_size=...)` without forwarding `max_chunk_size`, hardcoding `None` ("No cap"). Neither `contextual_prefix` nor `parent_overlap` is exposed on `_ProfilerLLMOutput`. `DocumentStructureAnalyzer.recommend_heuristic()` (`src/chunk_me/services/analyzer.py`) also emits uncapped `SemanticConfig`.
  2. **Coarse 3-slice sampling & fenced-only code detection:** `_extract_sample_excerpts()` inspects only 3 × 300-char snippets (start / 50% / end), missing multi-page code chapters and appendices (`sh1106.py`, `neopixel_ring.py`); `analyze()` only counts Markdown fences (` ``` ` / `~~~`), missing unfenced/indented code listings produced by `pymupdf4llm` on PDFs, and does not track `max_code_block_tokens`, `late_code_ratio`, or `paragraph_token_p95`.
  3. **Prompt & heuristic over-bias toward `semantic` on technical PDFs:** Both `_PROFILER_SYSTEM_PROMPT` and `recommend_heuristic()` steer any PDF with `bold_subheading_count >= 3` or `max_section_tokens > 800` directly to `semantic`, ignoring code/table density, page count, and Semantic's 2-pass embedding quota/latency overhead.
  4. **Uncalibrated confidence & missing HITL risk warnings:** The LLM routinely emits `0.95` without a calibration rubric or server-side cap, `ProfilerRecommendation` lacks `confidence_tier`, `calibration_factors`, `risk_warnings`, and `alternative_config`, and the `profiler_llm` Langfuse generation span logs a hardcoded `model="gemini-profiler"` without `total` usage or `cost_details`.

### Dependencies
- Zero new backend or frontend dependencies.
- Zero database migrations (all additions to `DocumentFeatures` and `ProfilerRecommendation` use backward-compatible defaults so existing PostgreSQL JSONB rows and LangGraph checkpoints deserialize seamlessly).

### File Tree
```text
chunk_me/
├── src/chunk_me/
│   ├── schemas/
│   │   └── profiler.py                  # Add technical variance fields, confidence_tier, calibration_factors, risk_warnings & alternative_config
│   ├── services/
│   │   └── analyzer.py                  # 5-zone stratified sampling, multi-signal unfenced code detector, rebalanced heuristic
│   └── agents/
│       └── profiler.py                  # Non-nullable LLM parameter forwarding, semantic max_size guardrail, alternative_config, calibrated confidence & Langfuse usage/cost
├── frontend/src/
│   ├── api/types.ts                     # Mirror optional DocumentFeatures & ProfilerRecommendation fields
│   └── components/left-pane/
│       ├── ProfilerCard.tsx             # Color-coded tier + % badge, tooltip calibration breakdown, 3x2 grid tooltip enrichment & Risk/Trade-offs box
│       └── LeftPane.tsx                 # 1-click "Switch to <Alt Strategy>" button inside Human-in-the-Loop Approval card
└── tests/unit/
    ├── test_analyzer.py                 # 5-zone sampling, multi-signal unfenced/late code detection & heuristic tests
    └── test_profiler_agent.py           # Parameter forwarding, bounded semantic max_size, alternative_config, confidence caps, risk_warnings & legacy deserialization
```

### Core Components & Contracts

1. **Stratified Multi-Section Sampling & Multi-Signal Unfenced Code Detection (`services/analyzer.py`, `schemas/profiler.py`)**:
   - **5-Zone Stratified Sampling (`sample_excerpts` + `sample_zones`):** Populate `sample_excerpts` with stratified slices across 5 document bands — early (`~10%`), early-mid (`~30%`), middle (`~50%`), late-mid (`~70%`), and late/appendix (`~90%`) — plus a targeted capture of the densest detected code block or table hotspot (`code_hotspot`), while `sample_zones: list[str]` stores the matching zone labels (e.g., `["10%", "30%", "50%", "70%", "90%", "code_hotspot"]`) so full text is never duplicated in PostgreSQL JSONB.
   - **Multi-Signal Contiguous-Run Unfenced PDF Code Detector:** Extend `DocumentStructureAnalyzer.analyze()` beyond fenced Markdown blocks (` ``` ` / `~~~`) to count unfenced runs of `>= 2` consecutive lines matching strong code syntax markers (`def `, `class `, `import `, `from ... import`, decorators `@...`, `#include`, calls/assignments containing `()/{}/;`, hex registers `0x...`, or 4+ space indented code lines), while **explicitly excluding** Markdown bullet/numbered lists, blockquotes (`>`), and Markdown tables (`|...|`).
   - **Backward-Compatible `DocumentFeatures` Signals:** Add defaulted fields (`max_code_block_tokens: int = 0`, `paragraph_token_p95: float = 0.0`, `late_code_ratio: float = 0.0`, `has_mixed_code_and_prose: bool = False`, `sample_zones: list[str] = Field(default_factory=list)`) while keeping all existing fields intact.

2. **Profiler Schema, Prompt, Guardrails & Quota Awareness (`agents/profiler.py`, `services/analyzer.py`)**:
   - **Gemini-Schema-Safe Parameter Wiring:** Extend flat `_ProfilerLLMOutput` with non-nullable fields compatible with Gemini JSON Schema mode — `semantic_max_chunk_size: int = 1024` (`0` = uncapped on tiny prose docs), `parent_overlap: int = 0`, `contextual_prefix: bool = False`, alongside `max_chunk_size: int = 800` for `markdown` — and update `_llm_output_to_recommendation()` to forward `SemanticConfig.max_chunk_size`, `ParentChildConfig.parent_overlap`, and `contextual_prefix` across all four `ChunkingConfig` variants.
   - **Rebalanced Strategy Prompt, Heuristic & `contextual_prefix` Default:**
     - Update `_PROFILER_SYSTEM_PROMPT` and `recommend_heuristic()` so large mixed code + prose technical manuals (`page_count >= 8` or `token_count >= 6000` with significant code or tables) prefer `parent_child` (with `parent_overlap > 0` and `contextual_prefix=True`) or `recursive` (`contextual_prefix=True`), rather than unconditionally picking `semantic` whenever `bold_subheading_count >= 3`.
     - Recommend `contextual_prefix=True` by default on multi-section documents (`page_count >= 4` or `header_count >= 3`).
     - Keep `embedding_provider="gemini"` as the default (never silently switch providers behind the user's back), and emit an advisory note in `risk_warnings` on large documents (or 2-pass `semantic`) suggesting OpenRouter embeddings if Gemini free-tier HTTP 429 quota limits occur.
   - **Parameter Guardrail + 1-Click Alternative (Transparent Strategy):** Never silently rewrite the LLM's chosen strategy: keep it transparent, enforce a bounded `SemanticConfig.max_chunk_size` cap (`800–1024` tokens, never `None`) whenever `semantic` is selected on documents with detected code blocks (`code_block_count > 0` or `code_ratio >= 0.08`), dense tables (`table_ratio >= 0.05`), or length `token_count >= 3000`, append an explicit warning in `risk_warnings`, and populate `alternative_config: ChunkingConfig | None = None` (e.g., `Parent-Child` or `Recursive` with `contextual_prefix=True`) when an alternative is advisable.
   - **Langfuse Observation Accuracy:** Update the `profiler_llm` generation span in `agents/profiler.py` to log actual `model=result.model`, `usage_details={"input": ..., "output": ..., "total": ...}`, and `cost_details={"total": ...}` via `calculate_cost_usd`.

3. **Calibrated Confidence, Tooltip Breakdown & Clean LeftPane UI (`schemas/profiler.py`, `agents/profiler.py`, `frontend/src/api/types.ts`, `ProfilerCard.tsx`, `LeftPane.tsx`)**:
   - **Schema Extensions:** Add backward-compatible fields on `ProfilerRecommendation` (mirrored as optional in `frontend/src/api/types.ts`):
     - `confidence_tier: Literal["high", "medium", "low"] = "medium"`
     - `calibration_factors: list[str] = Field(default_factory=list)`
     - `risk_warnings: list[str] = Field(default_factory=list)`
     - `alternative_config: ChunkingConfig | None = None`
   - **Calibration Rubric & Server-Side Ceilings:** Replace uncalibrated `0.95` confidence outputs with explicit rubric tiers enforced deterministically in Python (recording each active cap in `calibration_factors`):
     - `high` (`0.80–0.88`): reserved strictly for clean, low-variance, single-format documents with consistent section/paragraph sizing.
     - `medium` (`0.65–0.79`): multi-page technical PDFs with mixed prose, code, tables, or late-section skew (capped below `0.80` whenever `has_mixed_code_and_prose` or `page_count >= 8` or `paragraph_token_p95` variance is high).
     - `low` (`0.45–0.64`): highly heterogeneous/skewed documents, ambiguous heuristic fallbacks, or layouts where chunk size variance remains high.
   - **LeftPane HITL UI (`ProfilerCard.tsx`, `LeftPane.tsx`):**
     - Keep the clean **3×2 stat grid** in `ProfilerCard.tsx`, folding `max_code_block_tokens`, `late_code_ratio`, and `paragraph_token_p95` into the existing `Code` and `Tokens` tile tooltips.
     - Render a color-coded badge (`AI · Medium (74%)` — emerald for `high`, amber for `medium`, rose for `low`) whose tooltip lists `calibration_factors`.
     - Display a single compact **Risk & Trade-offs** block inside `ProfilerCard.tsx` (avoiding duplicate warning banners in `LeftPane.tsx`).
     - Inside the **Human-in-the-Loop Approval** card in `LeftPane.tsx`, render a 1-click **"Switch to `<Alt Strategy>`"** toggle button whenever `alternative_config` is present (updating `StrategyForm`'s `initialConfig` cleanly and resetting toggle state on document switch; `GET /api/v1/documents/{id}/profiler` hydrates everything automatically on page refresh).

4. **Unit Tests & Arena Strategy Comparison Benchmark (`tests/unit/test_analyzer.py`, `tests/unit/test_profiler_agent.py`)**:
   - **Unit Tests:**
     - `test_analyzer.py`: 5-zone stratified sampling coverage (`sample_excerpts` + `sample_zones`) across synthetic multi-chapter documents, multi-signal unfenced Python/PIO code listing detection (excluding lists, tables, and blockquotes), `late_code_ratio` & `paragraph_token_p95` calculation, `contextual_prefix=True` heuristic recommendations, and rebalanced recommendations on code-heavy technical PDFs.
     - `test_profiler_agent.py`: `_llm_output_to_recommendation` forwarding of `SemanticConfig.max_chunk_size`, `ParentChildConfig.parent_overlap`, and `contextual_prefix`; deterministic `max_chunk_size` cap + `alternative_config` + Gemini quota warning when LLM returns uncapped `semantic` on code-heavy/long docs; confidence ceiling + `calibration_factors` enforcement; `profiler_llm` model/usage/cost logging; and backward-compatible deserialization of legacy `DocumentFeatures` / `ProfilerRecommendation` JSON payloads.
   - **Arena Strategy Comparison Benchmark (`RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf`):**
     - Index the 54-page Raspberry Pi Pico Python SDK with both:
       - **Side A (Baseline):** `Semantic Breakpoints (breakpoint=0.8, min_size=100, max_size=No cap)`
       - **Side B (Calibrated):** The hardened Profiler's calibrated recommendation (`Parent-Child` / `Recursive + contextual_prefix` or bounded `Semantic`)
     - Run 4–5 targeted queries in Arena `Strategy Comparison` mode covering multi-page PIO/Python listings (`neopixel_ring.py`, `sh1106.py`), register/pinout tables, and callout notes; inspect chunk count, chunk token variance, `near_miss_chunks`, and `LLM-as-a-Judge` scores (`faithfulness`, `answer_relevancy`, `citation_accuracy`), recording the findings in `docs/DEV_LOG.md`.

### Verification Steps & Definition of Done
1. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .` -> 0 errors.
2. `uv run pytest -v` -> all unit and integration tests pass (including new sampling, guardrail, calibration, alternative-config, and backward-compatibility tests in `tests/unit/test_analyzer.py` and `tests/unit/test_profiler_agent.py`).
3. `cd frontend && npm run build` -> passes `tsc -b && vite build` with 0 TypeScript errors.
4. Manual Arena `Strategy Comparison` benchmark on `RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf` comparing raw `Semantic (0.8, min=100, No cap)` vs. the calibrated recommendation across code listings, tables, and callouts.
5. Append Milestone 13 entry (including benchmark observations and trade-offs) to `docs/DEV_LOG.md`.
