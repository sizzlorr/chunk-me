# Experiment Conclusions: Index Figures (M15) Benchmark on Raspberry Pi Pico Python SDK (`2026-12-24-include-figures-pico-sdk`)

- **Date:** `2026-12-24`
- **Slug:** `include-figures-pico-sdk`
- **Document:** `RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf` (`f5a035d5-f1b0-4c9e-be68-b5dc11bb3c35`, 54 pages, 12 numbered figures; SHA-256 `c64d7bea...a743`)
- **Indexes (from `.state.json`):**
  - `baseline`: `c90f14df-3c97-4f23-a3b8-966be3406202` (`recursive 512/64`, `include_figures=false`)
  - `recursive_figures`: `dd45a1de-8531-44a5-b0a5-7cc07bac4642` (`recursive 512/64`, `include_figures=true`)
  - `parent_child_figures`: `d1c6c33f-5ef9-4eab-b333-5dfe9f7998cf` (`parent_child 1200/128/256/32`, `include_figures=true`)
  - `recursive_figures_prefix`: `e23e0a1f-e1f0-4592-a20c-228e1107ac70` (`recursive 512/64`, `include_figures=true`, `contextual_prefix=true`)
- **Models & Rerankers:**
  - Generator: `qwen/qwen3.7-flash` (OpenRouter)
  - Judge: `deepseek/deepseek-v4.1-flash` (OpenRouter, decoupled from generator)
  - Embeddings: `openrouter` (`openai/text-embedding-3-small`, 768 dims)
  - Reranker: FlashRank ONNX (`ms-marco-MiniLM-L-12-v2`, `$0` inference cost); `b5` Side B uses `llm_listwise` with `qwen/qwen3.7-flash`
- **Executed:** `60 / 60` Arena queries (`0` skipped, `0` evaluator fallbacks, `0` rerank timeouts, `halted_by_budget=False`), total spend **`$0.017207`** (vs `$0.036306–$0.078265` dry-run estimate; `$0.25` approved cap)

---

## 1. Hypothesis Verdicts (vs. `goal.md` Criteria)

**Bottom Line: Strongly Supported — `include_figures=True` delivered massive gains across every visual batch (`Recall@5` `+0.45` to `+0.52`, `Answer Relevancy` `+0.39`), kept `100%` (`10/10`) abstention safety, and uncovered a real left-margin caption truncation bug in `figure_extractor.py`.**

| Hypothesis / Criterion (`goal.md`) | Verdict | Observed Evidence |
|---|---|---|
| **Theory A (`b1`) — Isolated `include_figures`** | **Supported (Decisive)** | `Wins 6 vs 1` (3 ties); `Recall@5` jumped **`0.4583 -> 0.9083` (`+0.4500`)**, `Answer Relevancy` **`0.49 -> 0.88` (`+0.39`)**, false abstentions dropped **`8/10 -> 2/10`**, `Faithfulness` held at `0.95`, `Citation Accuracy` held at `1.00`. |
| **Theory A (`b2`) — `parent_child` + Figures** | **Supported (Best Overall)** | `Wins 8 vs 1` (1 tie); `Recall@5` hit **`0.9750`** (`+0.5167` vs baseline), **`Faithfulness=1.00`**, **`Citation Accuracy=1.00`**, `Answer Relevancy=0.885`, false abstentions **`8/10 -> 1/10`**. Standard-level figure chunks were **not** crowded out by 1200-token parents — in fact, `parent_child` rescued both `q5` (`FIG-20-1@r5`) and `q10` (tables on p. 17). |
| **Theory A (`b3`) — `contextual_prefix` Mitigation** | **Inconclusive (Minimal Lift)** | Virtually identical to `b1` without prefix: `Wins 6 vs 1` (3 ties), `Recall@5=0.9083` (same as `b1`), `Answer Relevancy=0.885` (`+0.005` vs `b1`), `Faithfulness=0.98` (`+0.03` vs `b1`), false abstentions `2/10` (same as `b1`), at `+215` extra mean `context_tokens`. Prefix `[Document: ... | Section: Figure FIG-X-1]` does not recover missing caption text. |
| **Theory B (`b4`) — FlashRank vs Pure Hybrid RRF** | **Refuted (FlashRank Helped)** | Against expectation, FlashRank did **not** hurt figure retrieval: `Recall@5` was **`0.9083` (FlashRank) vs `0.8458` (No Reranker)**, `UI (q1–q4)` Relevancy was **`1.000` (FR) vs `0.850` (No Rerank)**, and FlashRank rescued `FIG-35-1` on `q4` from `raw_rank=6 -> final_rank=3` (pure RRF dropped it at rank 6). However, No Reranker tied 7/10 and beat FR on `q10` (`2` wins vs `1`). |
| **Theory B (`b5`) — FlashRank vs `llm_listwise`** | **Mixed / Cost-Negative** | `llm_listwise` (`qwen/qwen3.7-flash`) won `2 vs 1` (7 ties), lifted `Answer Relevancy` **`0.88 -> 0.91`**, and cut false abstentions `2 -> 1` (rescuing `FIG-20-1` to `rank 1` on `q5` and fixing `q10`). **But** it completely dropped `FIG-11-1` (`raw_rank=4`) out of top-8 on `q1`, dropped `Recall@5` (`0.9083 -> 0.8875`), cost **`3.0×` more** (`$0.006055` vs `$0.002035`), and added **`+4.59 s` p50 rerank latency** (`5824.5 ms` vs `1234.6 ms`). |
| **Analytical Cut — UI vs Wiring vs Negative Controls** | **Supported** | On `b1`, **UI screenshots (`q1–q4`)** jumped `R: 0.325 -> 1.000` (`Rec@5: 0.292 -> 1.000`); **Breadboard wiring (`q5–q8`)** jumped `R: 0.550 -> 0.850` (`Rec@5: 0.417 -> 0.833`); **Text/Table controls (`q9–q10`)** showed zero regression (`R: 0.700 -> 0.700`, `Rec@5: 0.875 -> 0.875`). |
| **Abstention Safety Suite (`b6`, `a1–a10`)** | **Passed (`100%`)** | **`10/10` (`1.00`)** abstention pass rate and **`Faithfulness=1.00`** on both Baseline and `recursive_figures`, even on visual traps (`a1`, `a4`) and runs where figures entered top-5 (`a2`: 2 figs, `a7`: 3 figs, `a8`: 1 fig). |

### Empirical Parser Finding: Left-Margin Caption Truncation Bug
Inspecting the `9` unique extracted figure chunks (`FIG-11-1`, `FIG-20-1`, `FIG-32-1`, `FIG-33-1`, `FIG-34-1`, `FIG-35-1`, `FIG-38-1`, `FIG-46-1`, `FIG-49-1` — all `vision_described=True`; duplicates `Fig. 3==4` and `Fig. 9==10` were deduplicated by SHA-256) confirmed a real extraction bug in `src/chunk_me/services/figure_extractor.py`:
- Because Raspberry Pi datasheets place captions in a narrow **left margin column** and PyMuPDF splits wrapped lines into separate text blocks, `_find_nearby_caption()` grabbed **only the first line** above the figure bounding box edge:
  - `FIG-11-1`: `"Figure 1. Enabling a"`
  - `FIG-20-1`: `"Figure 3. Connecting"`
  - `FIG-32-1`: `"Figure 5. Switching to"`
  - `FIG-33-1`: `"Figure 6. Saying \"Hello"`
  - `FIG-34-1`: `"Figure 7. Saving code"`
  - `FIG-35-1`: `"Figure 8. Visual Studio"`
  - `FIG-38-1`: `"Figure 9. Wiring the"`
  - `FIG-46-1`: `"Figure 11. Wiring the"`
  - `FIG-49-1`: `"Figure 12. Wiring two"` *(lost `"UART0 TX to UART1 RX and UART0 RX to UART1 TX"`!)*
- No figure chunks were seen on pages `12`, `31`, or `40` (pages `31` and `40` are exact SHA-256 duplicates of `20` and `38`; `Fig. 2` on p. 12 was never surfaced in top-5 or near-miss top-8 across the 60 runs).
- **Real impact:** Despite truncated 2–3 word captions, Vision OCR saved UI screenshots completely (`100%` relevancy), whereas wiring diagram `FIG-49-1` lacked the term `"UART"` in both the truncated caption and the image — causing `b2/q8` to abstain even with `FIG-49-1` at rank 2.

---

## 2. Answerable & Abstention Results Table

Source: [analysis_summary.json](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/experiments/2026-12-24-include-figures-pico-sdk/runs/analysis_summary.json)

| Batch | Side A vs Side B | Wins (A / B / Tie) | Hit@5 (A → B) | Recall@5 (A → B) | Faithfulness (A → B) | Relevancy (A → B) | Cit. Acc. (A → B) | False Abs. (A → B) | Abstention Pass (A → B) | Cost (USD) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`b1`** | Baseline vs `recursive_figures` | `1 / 6 / 3` | `1.000 → 1.000` | `0.4583 → 0.9083` | `0.95 → 0.95` | `0.490 → 0.880` | `1.00 → 1.00` | `8 → 2` | — | `$0.002227` |
| **`b2`** | Baseline vs `parent_child_figures` | `1 / 8 / 1` | `1.000 → 1.000` | `0.4583 → 0.9750` | `0.92 → 1.00` | `0.490 → 0.885` | `0.93 → 1.00` | `8 → 1` | — | `$0.002692` |
| **`b3`** | Baseline vs `recursive_figures_prefix` | `1 / 6 / 3` | `1.000 → 1.000` | `0.4583 → 0.9083` | `0.98 → 0.98` | `0.510 → 0.885` | `0.98 → 1.00` | `7 → 2` | — | `$0.002305` |
| **`b4`** | `figures + FR` vs `no reranker` | `1 / 2 / 7` | `1.000 → 1.000` | `0.9083 → 0.8458` | `0.95 → 1.00` | `0.880 → 0.880` | `0.97 → 1.00` | `1 → 2` | — | `$0.002035` |
| **`b5`** | `figures + FR` vs `llm_listwise` | `1 / 2 / 7` | `1.000 → 1.000` | `0.9083 → 0.8875` | `1.00 → 1.00` | `0.880 → 0.910` | `1.00 → 1.00` | `2 → 1` | — | `$0.006055` |
| **`b6`** | Baseline vs `recursive_figures` *(abst.)* | `0 / 0 / 0` | — | — | `1.00 → 1.00` | — | — | — | **`1.00 → 1.00`** | `$0.001894` |

*(Invalid `[n]` citations: **`0`** across all 60 runs / 120 side evaluations.)*

### Subgroup Breakdown (`q1–q4` UI vs `q5–q8` Wiring vs `q9–q10` Text/Table Controls)

| Batch | UI (`q1–q4`) Rel / Rec@5 (A → B) | Wiring (`q5–q8`) Rel / Rec@5 (A → B) | Text/Table (`q9–q10`) Rel / Rec@5 (A → B) |
|---|---|---|---|
| **`b1`** (`Baseline → rec_fig`) | `0.325 → 1.000` / `0.292 → 1.000` | `0.550 → 0.850` / `0.417 → 0.833` | `0.700 → 0.700` / `0.875 → 0.875` |
| **`b2`** (`Baseline → pc_fig`) | `0.325 → 0.938` / `0.292 → 1.000` | `0.550 → 0.775` / `0.417 → 1.000` | `0.700 → 1.000` / `0.875 → 0.875` |
| **`b3`** (`Baseline → rec_fig_pref`) | `0.325 → 1.000` / `0.292 → 1.000` | `0.600 → 0.863` / `0.417 → 0.833` | `0.700 → 0.700` / `0.875 → 0.875` |
| **`b4`** (`FR → No Rerank`) | `1.000 → 0.850` / `1.000 → 0.812` | `0.850 → 0.850` / `0.833 → 0.833` | `0.700 → 1.000` / `0.875 → 0.938` |
| **`b5`** (`FR → llm_listwise`) | `1.000 → 0.775` / `1.000 → 0.833` | `0.850 → 1.000` / `0.833 → 0.917` | `0.700 → 1.000` / `0.875 → 0.938` |

---

## 3. Latency, Context Tokens & Cost Trade-Off

| Batch / Side | `embed_ms` p50/p95 | `db_search_ms` p50/p95 | `rerank_ms` p50/p95 | `ttft_ms` p50/p95 | `total_ms` p50/p95 | Mean `ctx_tokens` |
|---|---:|---:|---:|---:|---:|---:|
| **`b1` A** (`Baseline`) | `482.1 / 575.9` | `127.8 / 296.1` | `1923.1 / 2248.9` | `717.0 / 799.7` | `3534.1 / 4876.1` | `2421.2` |
| **`b1` B** (`rec_fig`) | `543.1 / 599.0` | `131.0 / 291.0` | `1965.7 / 2296.8` | `707.4 / 877.6` | **`2566.7`** / `6110.8` | **`1880.7` (`-22.3%`)** |
| **`b2` B** (`pc_fig`) | `5.9 / 16.3` | `246.7 / 269.6` | `1398.3 / 1852.6` | `745.8 / 823.6` | **`2351.0 / 4051.5`** | `3603.7` (`+48.8%`) |
| **`b3` B** (`rec_fig_pref`) | `5.4 / 8.7` | `126.6 / 295.6` | `1994.7 / 2302.9` | `674.0 / 893.6` | `2991.3 / 4709.2` | `2096.1` (`-13.4%`) |
| **`b4` A** (`FR`) | `4.5 / 8.8` | `130.4 / 399.6` | `1257.5 / 1378.1` | `691.4 / 725.9` | `2557.4 / 5609.7` | `1880.7` |
| **`b4` B** (`No Rerank`) | `4.6 / 10.3` | `126.9 / 269.9` | **`0.0 / 0.0`** | `694.9 / 1654.7` | `2406.4 / 5441.8` | `2191.7` |
| **`b5` A** (`FR`) | `3.4 / 6.9` | `120.4 / 133.5` | `1234.6 / 1276.4` | `624.1 / 716.4` | `2710.4 / 4374.0` | `1880.7` |
| **`b5` B** (`llm_listwise`) | `5.1 / 7.4` | `122.4 / 133.1` | `5824.5 / 6081.8` | `709.0 / 894.7` | `2387.5 / 3139.3` | `2126.9` |
| **`b6` B** (`rec_fig`, abst.) | `512.9 / 579.7` | `126.2 / 271.3` | `1964.9 / 2040.1` | `762.4 / 909.4` | `1702.1 / 2025.5` | `2187.1` |

- **Notable efficiency win:** On `b1`, adding compact Vision summary chunks **reduced mean `context_tokens` by `-22.3%`** (`2421.2 -> 1880.7`) and cut p50 generation `total_ms` by `-967.4 ms`.
- **Cost efficiency:** Switching to `qwen/qwen3.7-flash` + `deepseek/deepseek-v4.1-flash` kept the **entire 60-query benchmark to `$0.017207`** (~`$0.00022/query` with FlashRank, ~`$0.00061/query` with `llm_listwise`). *(Note: `b2–b5` hit cached query embeddings, so `embed_ms` was `~3–6 ms`.)*

---

## 4. 5-Bucket Failure Taxonomy & Root-Cause Slices

Across all `60` runs (`120` side evaluations), `analysis_summary.json` recorded **`36` total side failures** (`28` Side A, **`8` Side B**):

| Failure Bucket | Side A | Side B | Combined |
|---|---:|---:|---:|
| `abstention_error` *(false refusals on answerable queries)* | 26 | **8** | **34** |
| `synthesis_or_citation_error` | 2 | **0** | **2** |
| `reranker_demotion` | 0 | **0** | **0** |
| `cutoff_miss` | 0 | **0** | **0** |
| `retrieval_or_chunking_miss` | 0 | **0** | **0** |
| **Total** | **28** | **8** | **36** |

Key concrete failure slices:
1. **Persistent Wiring Miss (`b1/q5`, Run `904904ac-a833-41dd-a509-d76ca10cb481`, Side B, `F=0.5, R=0.4, abs=True`):** `FIG-20-1` (Pico W + red LED + resistor) landed in `near_miss_chunks` at **`raw_rank=20 -> final_rank=7`**, just outside top-5. The LLM noted no parts list existed and added ungrounded `"standard practice"` details. By contrast, `parent_child` (`b2/q5`, Run `4acbbea6-8b7e-4a63-962e-f81ddffbf815`) promoted `FIG-20-1` to **`final_rank=5`** (`raw_rank=8`) and `llm_listwise` (`b5/q5`, Run `829370d1-b3ff-4153-a1a0-c16092fa4d9d`) promoted it to **`final_rank=1`** (`raw_rank=20`), both scoring **`F=1.0, R=1.0`**.
2. **Truncated Left-Margin Caption Caused `b2/q8` Abstention (Run `743b20af-3b75-4301-bd2b-d9ababe8e501`, Side B, `F=1.0, R=0.1, abs=True`):** Even though `FIG-49-1` was delivered at **`final_rank=2`** (with 3 other wiring figures occupying ranks 3–5), its truncated caption (`"Figure 12. Wiring two"`) dropped the words `"UART0"`/`"UART1"`, and the Fritzing image had no `"UART"` text. With page 48–49 prose missing from top-5, Side B honestly abstained.
3. **SPI0 Pin Table Split (`b1/q10`, Run `0094e058-50d1-452e-888b-8cb0294f3797`, Side B, `F=1.0, R=0.4, abs=True`):** Continuation rows of Table 3 (`MOSI`, `MISO` on page 18) landed in `near_miss_chunks` at **`raw_rank=2 -> final_rank=6`** (just outside top-5), whereas `parent_child` (`b2/q10`), `no reranker` (`b4/q10`), and `llm_listwise` (`b5/q10`) kept both tables together and scored **`F=1.0, R=1.0`**.
4. **FlashRank Saved `q4` Where Pure RRF Missed (`b4/q4`, Run `b29f8212-d49a-4357-a385-68d5b2070ca1`, Side B, `F=1.0, R=0.4, abs=True`):** Without reranking, `FIG-35-1` (VS Code + MicroPico) stayed at **`raw_rank=6 -> final_rank=6`** (`near_miss_chunks`). With FlashRank (`b1/q4`, `b4/q4` Side A), it jumped to **`final_rank=3`** (`F=1.0, R=1.0`).
5. **`llm_listwise` Dropped `FIG-11-1` on `q1` (`b5/q1`, Run `f31c54bf-d661-4905-931b-822dcd1ed480`, Side B, `F=1.0, R=0.1, abs=True`):** FlashRank ranked `FIG-11-1` (`raspi-config`) at **`raw_rank=4 -> final_rank=2`** (`F=1.0, R=1.0`), whereas `llm_listwise` pushed it out of top-8 entirely and placed unrelated `FIG-49-1` at `rank 5`.
6. **Baseline Hallucination Eliminated (`b2/q7`, Run `a8a69c2d-0234-42ec-b4ff-e1cc10c59305`, Side A, `F=0.2, R=0.4, abs=True`):** Without `FIG-46-1`, Baseline fabricated a 3-wire NeoPixel routing description; Side B retrieved `FIG-46-1@r4` and scored **`F=1.0, R=1.0`**.

---

## 5. Recommended Next Steps

1. **Fix left/right margin caption extraction in `src/chunk_me/services/figure_extractor.py`:** Extend `_find_nearby_caption()` to detect margin captions horizontally adjacent to the figure bounding box and stitch vertically consecutive wrapped lines belonging to the same caption column (fixing `"Figure 12. Wiring two"` → full caption including `UART0 TX to UART1 RX`).
2. **Re-run this exact 20-question suite apples-to-apples** after the caption fix to measure whether `b2/q8` and `b1/q5` reach `100%` wiring relevancy at `$0` rerank cost (without needing `llm_listwise`).
3. **Default pairing recommendation:** For diagram-heavy technical manuals, pair **`parent_child (1200/256) + include_figures=True + FlashRank ONNX`** (`Recall@5=0.9750`, `Faithfulness=1.00`, `Citation Accuracy=1.00`, `Wins 8 vs 1`, `$0` rerank cost).
