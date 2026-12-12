← [Master Plan](../PLAN.md) · [Prev: M12](milestone-12-chunk-highlighting.md)

# Milestone 13: Profiler Agent Audit, Calibration & Risk-Aware HITL Hardening

### Goal & Scope
Audit, calibrate, and harden the LangGraph **Profiler Agent** (`extract_features -> recommend_config -> interrupt(approval)`) so structural analysis, strategy selection, parameter bounds, and confidence scoring remain reliable on complex, multi-section technical PDFs.

- **Real-World Trigger Case:** Uploading a 54-page hardware/MicroPython SDK (`RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf`) containing multi-page Python & PIO code listings (`sh1106.py`, `neopixel_ring.py`), register tables, and callout notes caused the Profiler Agent to recommend `Semantic Breakpoints` (`breakpoint=0.8`, `min_size=100`, `max_size=No cap`) at **95% confidence**.
- **Verified Root Causes in Current Codebase:**
  1. **Silent `max_chunk_size` drop on `SemanticConfig`:** In `src/chunk_me/agents/profiler.py`, `_ProfilerLLMOutput` defines `max_chunk_size`, yet `_llm_output_to_recommendation` constructs `SemanticConfig(breakpoint_threshold=..., min_chunk_size=...)` without forwarding `max_chunk_size`, hardcoding `None` ("No cap"). Neither `contextual_prefix` nor `parent_overlap` is exposed on `_ProfilerLLMOutput`. `DocumentStructureAnalyzer.recommend_heuristic()` (`src/chunk_me/services/analyzer.py`) also emits uncapped `SemanticConfig`.
  2. **Coarse 3-slice sampling & fenced-only code detection:** `_extract_sample_excerpts()` inspects only 3 × 300-char snippets (start / 50% / end), missing multi-page code chapters and appendices (`sh1106.py`, `neopixel_ring.py`); `analyze()` only counts Markdown fences (` ``` ` / `~~~`), missing unfenced/indented code listings produced by `pymupdf4llm` on PDFs, and does not track `max_code_block_tokens`, `late_code_ratio`, or `paragraph_token_p95`.
  3. **Prompt & heuristic over-bias toward `semantic` on technical PDFs:** Both `_PROFILER_SYSTEM_PROMPT` and `recommend_heuristic()` steer any PDF with `bold_subheading_count >= 3` or `max_section_tokens > 800` directly to `semantic`, ignoring code/table density, page count, and Semantic's 2-pass embedding quota/latency overhead.
  4. **Uncalibrated confidence & missing HITL risk warnings:** The LLM routinely emits `0.95` without a calibration rubric or server-side cap, `ProfilerRecommendation` lacks `confidence_tier` and `risk_warnings`, and the `profiler_llm` Langfuse generation span logs a hardcoded `model="gemini-profiler"` without `cost_details`.

### Dependencies
- Zero new backend or frontend dependencies.
- Zero database migrations (all additions to `DocumentFeatures` and `ProfilerRecommendation` use backward-compatible defaults so existing PostgreSQL JSONB rows and LangGraph checkpoints deserialize seamlessly).

### File Tree
```text
chunk_me/
├── src/chunk_me/
│   ├── schemas/
│   │   └── profiler.py                  # Add technical variance fields, confidence_tier & risk_warnings
│   ├── services/
│   │   └── analyzer.py                  # 5-zone stratified sampling, unfenced code detection, rebalanced heuristic
│   └── agents/
│       └── profiler.py                  # Expose max_chunk_size/contextual_prefix/parent_overlap, guardrails, calibrated confidence & Langfuse usage/cost
├── frontend/src/
│   ├── api/types.ts                     # Mirror optional DocumentFeatures & ProfilerRecommendation fields
│   └── components/left-pane/
│       ├── ProfilerCard.tsx             # Calibrated confidence tier badge, risk warnings, and extended tech signals
│       └── LeftPane.tsx                 # Surface HITL risk/trade-off warning banner before indexing starts
└── tests/unit/
    ├── test_analyzer.py                 # Multi-zone sampling, unfenced/late code detection & heuristic tests
    └── test_profiler_agent.py           # Bounded max_size, confidence caps, risk_warnings & legacy deserialization
```

### Core Components & Contracts

1. **Stratified Multi-Section Sampling & Technical Signal Extraction (`services/analyzer.py`, `schemas/profiler.py`)**:
   - **5-Zone Stratified Sampling (`sample_zones`):** Sample across 5 document bands — early (~10%), early-mid (~30%), middle (~50%), late-mid (~70%), and late/appendix (~90%) — plus targeted capture of the densest detected code block or table excerpt so late-chapter listings (`sh1106.py`, `neopixel_ring.py`) are always visible to the Profiler LLM.
   - **Unfenced & Indented PDF Code Detection:** Extend `DocumentStructureAnalyzer.analyze()` beyond fenced Markdown blocks to detect contiguous indented code blocks, Python/C/PIO syntax lines (`def `, `class `, `import `, `@rp2.asm_pio`, register bit-ops, indented blocks), and multi-line callout/table runs emitted by `pymupdf4llm`.
   - **Backward-Compatible `DocumentFeatures` Signals:** Add defaulted fields (`max_code_block_tokens: int = 0`, `paragraph_token_p95: float = 0.0`, `late_code_ratio: float = 0.0`, `has_mixed_code_and_prose: bool = False`, `sample_zones: list[str] = Field(default_factory=list)`) while keeping all existing fields intact.

2. **Profiler Schema, Prompt & Deterministic Safety Guardrails (`agents/profiler.py`, `services/analyzer.py`)**:
   - **Full Parameter Wiring:** Extend `_ProfilerLLMOutput` and `_llm_output_to_recommendation()` to forward:
     - `max_chunk_size` onto `SemanticConfig` (supporting bounded caps instead of dropping to `None`),
     - `parent_overlap` onto `ParentChildConfig`, and
     - `contextual_prefix` across all four `ChunkingConfig` variants.
   - **Rebalanced Strategy Prompt & Heuristic:**
     - Update `_PROFILER_SYSTEM_PROMPT` and `recommend_heuristic()` so large mixed code + prose technical manuals (`page_count >= 8` or `token_count >= 6000` with significant code or tables) prefer `parent_child` (with `parent_overlap > 0` and `contextual_prefix=True`) or `recursive` (`contextual_prefix=True`), rather than unconditionally selecting `semantic` whenever `bold_subheading_count >= 3`.
     - Note Semantic's 2-pass embedding cost/quota trade-off on long documents when configuring defaults.
   - **Deterministic Post-Processing Guardrail:** Whenever `semantic` is chosen on a document with detected code blocks (`code_block_count > 0` or `code_ratio >= 0.08`), dense tables (`table_ratio >= 0.05`), or length `token_count >= 3000`, enforce a bounded `max_chunk_size` cap (`800–1024` tokens, never `None`) and append an explicit risk warning explaining why the cap was applied.
   - **Langfuse Observation Accuracy:** Update the `profiler_llm` generation span in `agents/profiler.py` to log actual `model=result.model`, `usage_details={"input": ..., "output": ..., "total": ...}`, and `cost_details={"total": ...}` via `calculate_cost_usd`.

3. **Rubric-Based Confidence Calibration & HITL Risk Warnings (`schemas/profiler.py`, `agents/profiler.py`, `frontend/src/api/types.ts`, `ProfilerCard.tsx`, `LeftPane.tsx`)**:
   - **Schema Extensions:** Add backward-compatible fields on `ProfilerRecommendation`:
     - `confidence_tier: Literal["high", "medium", "low"] = "medium"`
     - `risk_warnings: list[str] = Field(default_factory=list)`
     Mirror both fields as optional in `frontend/src/api/types.ts`.
   - **Calibration Rubric & Server-Side Ceilings:** Replace uncalibrated `0.95` confidence outputs with explicit rubric tiers enforced deterministically in Python:
     - `high` (`0.80–0.88`): reserved strictly for clean, low-variance, single-format documents with consistent section/paragraph sizing.
     - `medium` (`0.65–0.79`): multi-page technical PDFs with mixed prose, code, tables, or late-section skew (capped below `0.80` whenever `has_mixed_code_and_prose` or `page_count >= 8` or `paragraph_token_p95` variance is high).
     - `low` (`0.45–0.64`): highly heterogeneous/skewed documents, ambiguous heuristic fallbacks, or layouts where chunk size variance remains high.
   - **HITL Approval UI (`ProfilerCard.tsx`, `LeftPane.tsx`):**
     - Render the calibrated confidence tier badge (`High` / `Medium` / `Low` + percentage) with tooltip explaining the calibration factors.
     - Display structured **Risk & Trade-off Notes** (e.g., *"Detected multi-page code listings in late chapters; capping max chunk size to 1024 tokens to prevent embedding dilution"*) directly inside `ProfilerCard.tsx` and highlight an amber advisory notice inside the **Human-in-the-Loop Approval** card in `LeftPane.tsx` before background embedding begins.

4. **Unit Tests & Arena Strategy Comparison Benchmark (`tests/unit/test_analyzer.py`, `tests/unit/test_profiler_agent.py`)**:
   - **Unit Tests:**
     - `test_analyzer.py`: 5-zone stratified sampling coverage across synthetic multi-chapter documents, unfenced Python/PIO code listing detection, `late_code_ratio` & `paragraph_token_p95` calculation, and rebalanced heuristic recommendations on code-heavy technical PDFs.
     - `test_profiler_agent.py`: `_llm_output_to_recommendation` forwarding of `SemanticConfig.max_chunk_size`, `ParentChildConfig.parent_overlap`, and `contextual_prefix`; deterministic `max_chunk_size` cap enforcement when LLM returns uncapped `semantic` on code-heavy docs; confidence ceiling enforcement; `risk_warnings` generation; `profiler_llm` usage/cost logging; and backward-compatible deserialization of legacy `DocumentFeatures` / `ProfilerRecommendation` JSON payloads.
   - **Arena Strategy Comparison Benchmark (`RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf`):**
     - Index the 54-page Raspberry Pi Pico Python SDK with both:
       - **Side A (Baseline):** `Semantic Breakpoints (breakpoint=0.8, min_size=100, max_size=No cap)`
       - **Side B (Calibrated):** The hardened Profiler's calibrated recommendation (`Parent-Child` / `Recursive + contextual_prefix` or bounded `Semantic`)
     - Run 4–5 targeted queries in Arena `Strategy Comparison` mode covering multi-page PIO/Python listings (`neopixel_ring.py`, `sh1106.py`), register/pinout tables, and callout notes; inspect chunk count, chunk token variance, `near_miss_chunks`, and `LLM-as-a-Judge` scores (`faithfulness`, `answer_relevancy`, `citation_accuracy`), recording the findings in `docs/DEV_LOG.md`.

### Verification Steps & Definition of Done
1. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .` -> 0 errors.
2. `uv run pytest -v` -> all unit and integration tests pass (including new sampling, guardrail, calibration, and backward-compatibility tests in `tests/unit/test_analyzer.py` and `tests/unit/test_profiler_agent.py`).
3. `cd frontend && npm run build` -> passes `tsc -b && vite build` with 0 TypeScript errors.
4. Manual Arena `Strategy Comparison` benchmark on `RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf` comparing raw `Semantic (0.8, min=100, No cap)` vs. the calibrated recommendation across code listings, tables, and callouts.
5. Append Milestone 13 entry (including benchmark observations and trade-offs) to `docs/DEV_LOG.md`.
