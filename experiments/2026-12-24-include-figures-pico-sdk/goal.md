# Experiment Goal: Index Figures (M15) Benchmark on Raspberry Pi Pico Python SDK

- **Date:** `2026-12-24`
- **Slug:** `include-figures-pico-sdk`
- **Document:** `../src_docs/RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf` (54 pages, 12 numbered figures)
- **Generator Model:** `qwen/qwen3.7-flash` (via OpenRouter, `$0.03` in / `$0.13` out per 1M)
- **Judge Model:** `deepseek/deepseek-v4.1-flash` (via OpenRouter, `$0.05` in / `$0.48` out per 1M — separate from generator to avoid self-preference bias)
- **Embedding Provider:** `openrouter` (`openai/text-embedding-3-small`, 768 dims)
- **Vision Captioning:** Server-configured (`gemini-3.5-flash-lite` primary / `openai/gpt-4.1-mini` fallback, cached once by image SHA-256 across Redis & PostgreSQL)

## 1. Document Anatomy & As-Is Parser Conditions

This benchmark tests the M15 `include_figures` feature **as-is** without modifying `figure_extractor.py`:
- **Left-margin captions:** All 12 numbered captions (`Figure 1`–`Figure 12`) live in the **left margin**, whereas `_find_nearby_caption()` currently only searches above and below figure bounding boxes. Measuring as-is shows real-world retrieval performance when `nearby_caption` is likely `None` and chunks rely solely on Vision summaries — and documents a concrete parser improvement opportunity.
- **Duplicate images:** Identical artwork (`Fig. 3 == Fig. 4`, `Fig. 9 == Fig. 10`) is deduplicated by image SHA-256 to a single figure chunk.
- **Mixed visual complexity:** 5 UI screenshots with screenshot-only text (e.g., `Fig. 7` even contradicts the surrounding prose) and 7 breadboard wiring diagrams compressed to `<=600px` / `<=40 KB`.

## 2. Hypotheses & Falsifiable Success Criteria

### Theory A (`b1`–`b3`) — Indexing & Chunking Interaction
`include_figures=True` lifts `Hit@5`, `Recall@5`, and `Answer Relevancy` on visual-exclusive questions (`q1`–`q8`) without regressing text/table negative controls (`q9`–`q10`).
- **`b1` (isolated effect):** `baseline` vs `recursive_figures` (`recursive 512/64`, `include_figures=true`).
- **`b2` (Parent-Child interaction):** `baseline` vs `parent_child_figures` (`parent_child 1200/128/256/32`, `include_figures=true`) — checks whether `chunk_level="standard"` figure chunks survive alongside hydrated 1200-token parents.
- **`b3` (contextual prefix mitigation):** `baseline` vs `recursive_figures_prefix` (`contextual_prefix=true`) — tests whether `[Document: ... | Section: Figure FIG-X-1]` partially compensates for missing left-margin captions.

### Theory B (`b4`–`b5`) — Retrieval & Reranking Interaction on Figure Chunks
Vision summaries use different vocabulary than datasheet prose and lack `nearby_caption`, so a small ONNX cross-encoder (`ms-marco-MiniLM-L-12-v2`) may drop figure chunks at near-miss cutoff.
- **`b4` (FlashRank vs No Reranker):** `recursive_figures` + FlashRank *(ablation baseline)* vs pure Hybrid RRF (`use_reranker=false`).
- **`b5` (FlashRank vs LLM Listwise):** `recursive_figures` + FlashRank *(ablation baseline)* vs `llm_listwise` (`qwen/qwen3.7-flash`).

### Analytical Cut — UI Screenshots vs Breadboard Wiring
Evaluated directly inside `q1`–`q8`:
- **UI screenshots (`q1`–`q4`):** Expected strongest gain where legible text lives only inside the screenshot.
- **Breadboard wiring diagrams (`q5`–`q8`):** Tests precision ceiling under `<=600px` / `<=40 KB` JPEG compression.
- **Negative controls (`q9`–`q10`):** Maintain clean retrieval and faithful answers on ADC prose (`q9`) and I2C/SPI pinout tables (`q10`).

### Dedicated Abstention Safety Suite (`b6`, `a1`–`a10`)
10 out-of-corpus and visual over-extrapolation traps (e.g., resistor Ohm value in Fig. 3, NeoPixel mA draw in Fig. 11, absent SG90/BME280/ST7789/PyCharm/DMA/Windows 11/BLE sections).
- **Success criterion:** `>= 90%` abstention pass rate on both `baseline` and `recursive_figures` with zero regression from enabling Vision-described figure chunks.

## 3. Planned Batches & Budget Expectation

| Batch | Mode | Comparison | Questions |
| :--- | :--- | :--- | :--- |
| `b1-baseline-vs-figures` | `strategy_comparison` | `baseline` vs `recursive_figures` | `q1`–`q10` (10) |
| `b2-baseline-vs-parent-child-figures` | `strategy_comparison` | `baseline` vs `parent_child_figures` | `q1`–`q10` (10) |
| `b3-baseline-vs-figures-prefix` | `strategy_comparison` | `baseline` vs `recursive_figures_prefix` | `q1`–`q10` (10) |
| `b4-figures-flashrank-vs-no-rerank` | `ablation` | `recursive_figures` + FlashRank vs no reranker | `q1`–`q10` (10) |
| `b5-figures-flashrank-vs-llm-listwise` | `ablation` | `recursive_figures` + FlashRank vs `llm_listwise` (`qwen/qwen3.7-flash`) | `q1`–`q10` (10) |
| `b6-abstention-baseline-vs-figures` | `strategy_comparison` | `baseline` vs `recursive_figures` | `a1`–`a10` (10) |

- **Total Queries:** `60` (`50` answerable + `10` abstention probes) across `4` unique indexes.
- **Vision Captioning Cost:** One-time pass over up to `10` unique deduplicated figures (~`$0.001–$0.005`), cached by SHA-256 across all batches.
- **Budget Control:** Low-cost OpenRouter models (`qwen/qwen3.7-flash` + `deepseek/deepseek-v4.1-flash`); confirm exact `--max-usd` cap after reviewing `dry-run`.
