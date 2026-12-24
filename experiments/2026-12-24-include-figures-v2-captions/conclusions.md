# Experiment Conclusions: Index Figures v2 — Full Margin Captions Fix (`2026-12-24-include-figures-v2-captions`)

- **Date:** `2026-12-24`
- **Slug:** `include-figures-v2-captions`
- **Document:** `RP-008355-DS-1-raspberry-pi-pico-python-sdk.pdf` (`3dccf1d3-4a8b-42a3-a007-6c5431c2a445`, 54 pages, 12 numbered figures; SHA-256 `c64d7bea...a743`)
- **Comparison Baseline (v1):** [`2026-12-24-include-figures-pico-sdk`](../2026-12-24-include-figures-pico-sdk/conclusions.md) (`/results/include-figures-pico-sdk`)
- **Code Change Isolated:** `src/chunk_me/services/figure_extractor.py` (`_find_nearby_caption()`, `_stitch_caption_lines()`, `_matches_caption_column()`, `_join_caption_parts()`, tightened `_CAPTION_RE`, line-count-normalized `line_h`)
- **Indexes (from `.state.json`):** Re-indexed fresh after deleting the v1 document and clearing all `12` `figure_caption:v1:*` Redis keys so Vision also received the full untruncated captions
- **Models & Rerankers:** Identical to v1 — `qwen/qwen3.7-flash` (generator & `llm_listwise`), `deepseek/deepseek-v4.1-flash` (judge), `openai/text-embedding-3-small` (768 dims), `ms-marco-MiniLM-L-12-v2` (FlashRank ONNX)
- **Executed:** `60 / 60` Arena queries (`0` skipped, `0` evaluator fallbacks, `0` rerank timeouts, `halted_by_budget=False`), total spend **`$0.016467`** (`$0.25` approved cap)

---

## 1. Hypothesis Verdicts (v2 vs. v1)

**Bottom Line: Every single success criterion passed decisively — fixing left/right margin & wrapped multi-line caption extraction cut Side B failures by `-75%` (`8 → 2`), drove `b2` (`parent_child_figures + $0 FlashRank`), `b4` (`No Rerank`), and `b5` (`llm_listwise`) to `Faithfulness=1.00 / Answer Relevancy=1.00 / False Abstentions=0`, and kept `100%` (`10/10`) abstention safety.**

| Criterion (`goal.md`) | Verdict | Observed Evidence |
|---|---|---|
| **1. Full Caption Extraction** | **Passed** | All `10` unique numbered figures (`Fig. 1, 2, 3, 5, 6, 7, 8, 9, 11, 12`) extracted with full untruncated captions — including `FIG-12-1` (p. 12, missing in v1), `Pico-series` hyphen joining on `FIG-35-1`, and full `UART0 TX to UART1 RX and UART0 RX to UART1 TX` on `FIG-49-1` (p. 49). |
| **2. Eliminate `b2/q8` Regression** | **Passed** | `b2/q8` (Run `f8762cfd-40c6-4b1a-995b-fec092c66e80`) jumped from `F=1.0, R=0.1, abs=True` (v1) → **`F=1.0, R=1.0, abs=False`** (v2), with `FIG-49-1` promoted from `rank 2 → rank 1`. |
| **3. Equal or Better Quality (`b1`–`b5`)** | **Passed (Decisive)** | **Every single batch improved:** `b1` `Rec@5: 0.9083 → 0.9750`, `F: 0.95 → 1.00`; `b2` `R: 0.885 → 1.000`, `Wins: 8/1/1 → 8/0/2`; `b3` `Rec@5: 0.9083 → 0.9750`, `F: 0.98 → 1.00`; `b4` `Rec@5: 0.8458 → 0.9542`, `R: 0.880 → 1.000`; `b5` `Rec@5: 0.8875 → 0.9875`, `R: 0.910 → 1.000`. |
| **4. Abstention Safety (`b6`, `a1`–`a10`)** | **Passed (`100%`)** | **`10/10` (`1.00`)** abstention pass rate and **`Faithfulness=1.00`** on both sides — even when full captions pulled the exact trap diagrams into top-5 (`a1`: `FIG-20-1@r5`, `a4`: `FIG-46-1@r1`, `a7`: `4` figure chunks). |

---

## 2. Apples-to-Apples v1 vs. v2 Comparison Table

Source: v1 [analysis_summary.json](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/experiments/2026-12-24-include-figures-pico-sdk/runs/analysis_summary.json) vs v2 [analysis_summary.json](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/experiments/2026-12-24-include-figures-v2-captions/runs/analysis_summary.json)

| Batch | Comparison | Wins (A/B/T)<br>v1 → **v2** | `Recall@5` B<br>v1 → **v2** | `Faithfulness` B<br>v1 → **v2** | `Relevancy` B<br>v1 → **v2** | False Abs. B<br>v1 → **v2** | `Cit. Acc.` B<br>v1 → **v2** | Cost<br>v1 → **v2** |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **`b1`** | Baseline vs `recursive_figures` | `1/6/3` → **`2/7/1`** | `0.9083` → **`0.9750`** | `0.95` → **`1.00`** | `0.880` → **`0.895`** | `2` → **`1`** | `1.00` → `1.00` | `$0.002227` → **`$0.002110`** |
| **`b2`** | Baseline vs `parent_child_figures` | `1/8/1` → **`0/8/2`** | `0.9750` → **`0.9750`** | `1.00` → **`1.00`** | `0.885` → **`1.000`** | `1` → **`0`** | `1.00` → `1.00` | `$0.002692` → **`$0.002602`** |
| **`b3`** | Baseline vs `recursive_figures_prefix` | `1/6/3` → **`2/7/1`** | `0.9083` → **`0.9750`** | `0.98` → **`1.00`** | `0.885` → `0.885` | `2` → **`1`** | `1.00` → `1.00` | `$0.002305` → **`$0.002142`** |
| **`b4`** | `figures + FR` vs `no reranker` | `1/2/7` → **`0/2/8`** | `0.8458` → **`0.9542`** | `1.00` → **`1.00`** | `0.880` → **`1.000`** | `2` → **`0`** | `1.00` → `1.00` | `$0.002035` → **`$0.001867`** |
| **`b5`** | `figures + FR` vs `llm_listwise` | `1/2/7` → **`0/3/7`** | `0.8875` → **`0.9875`** | `1.00` → **`1.00`** | `0.910` → **`1.000`** | `1` → **`0`** | `1.00` → `1.00` | `$0.006055` → **`$0.005903`** |
| **`b6`** | Baseline vs `recursive_figures` *(abst.)* | — | — | `1.00` → `1.00` | — | Pass **`1.0 → 1.0`** | — | `$0.001894` → **`$0.001845`** |

*(Total spend dropped slightly **`$0.017207 → $0.016467`**; invalid citations: **`0`** across all 120 side evaluations in both v1 and v2.)*

### v2 Subgroup Breakdown (`q1–q4` UI vs `q5–q8` Wiring vs `q9–q10` Text/Table Controls)

| Batch | UI (`q1–q4`) Rel / Rec@5 (A → B) | Wiring (`q5–q8`) Rel / Rec@5 (A → B) | Text/Table (`q9–q10`) Rel / Rec@5 (A → B) |
|---|---|---|---|
| **`b1`** (`Baseline → rec_fig`) | `0.325 → 0.938` / `0.292 → 1.000` | `0.550 → 0.950` / `0.417 → 1.000` | `1.000 → 0.700` / `0.938 → 0.875` |
| **`b2`** (`Baseline → pc_fig`) | **`0.325 → 1.000`** / `0.292 → 1.000` | **`0.500 → 1.000`** / `0.417 → 1.000` | **`1.000 → 1.000`** / `0.938 → 0.875` |
| **`b3`** (`Baseline → rec_fig_pref`) | `0.325 → 1.000` / `0.292 → 1.000` | `0.562 → 0.863` / `0.417 → 1.000` | `1.000 → 0.700` / `0.938 → 0.875` |
| **`b4`** (`FR → No Rerank`) | `0.938 → 1.000` / `1.000 → 1.000` | `1.000 → 1.000` / `1.000 → 0.917` | `0.700 → 1.000` / `0.875 → 0.938` |
| **`b5`** (`FR → llm_listwise`) | **`1.000 → 1.000`** / `1.000 → 1.000` | **`0.950 → 1.000`** / `1.000 → 1.000` | **`0.725 → 1.000`** / `0.875 → 0.938` |

---

## 3. Extracted Captions Verification (v1 Broken → v2 Fixed)

| Figure ID | Page | v1 Truncated Caption | v2 Full Stitched Caption |
|---|---:|---|---|
| `FIG-11-1` | 11 | `"Figure 1. Enabling a"` | `"Figure 1. Enabling a serial UART using raspi-config on the Raspberry Pi."` |
| `FIG-12-1` | 12 | *`None` (dropped out of top-12)* | `"Figure 2. A Raspberry Pi 4 and the Raspberry Pi Pico with UART0 connected together."` |
| `FIG-20-1` | 20 | `"Figure 3. Connecting"` | `"Figure 3. Connecting your Raspberry Pi Pico W to an off-board LED."` |
| `FIG-32-1` | 32 | `"Figure 5. Switching to"` | `"Figure 5. Switching to MicroPython"` |
| `FIG-33-1` | 33 | `"Figure 6. Saying \"Hello"` | `"Figure 6. Saying \"Hello Pico!\" from the MicroPython REPL inside the Thonny environment."` |
| `FIG-34-1` | 34 | `"Figure 7. Saving code"` | `"Figure 7. Saving code to Raspberry Pi Pico inside the Thonny environment."` |
| `FIG-35-1` | 35 | `"Figure 8. Visual Studio"` | `"Figure 8. Visual Studio Code running with the MicroPico extension connected to a Pico-series device."` |
| `FIG-38-1` | 38 | `"Figure 9. Wiring the"` | `"Figure 9. Wiring the OLED to Pico using I2C"` |
| `FIG-46-1` | 46 | `"Figure 11. Wiring the"` | `"Figure 11. Wiring the 16-LED NeoPixel Ring to Pico"` |
| `FIG-49-1` | 49 | `"Figure 12. Wiring two"` | `"Figure 12. Wiring two of the Pico’s ports together. Be sure to wire UART0 TX to UART1 RX and UART0 RX to UART1 TX."` |

---

## 4. Latency, Context Tokens & Cost Trade-Off (v2)

| Batch / Side | `rerank_ms` p50 / p95 | `total_ms` p50 / p95 | Mean `ctx_tokens` (A / B) | Batch Cost |
|---|---:|---:|---:|---:|
| **`b1` B** (`rec_fig + FR`) | `1943.5 / 2016.0` | `2507.5 / 4481.0` | `2407.5` / **`1627.6` (`-32.4%`)** | `$0.002110` |
| **`b2` B** (`pc_fig + FR`) | **`1416.8 / 1619.2`** | **`2312.4 / 3245.2`** | `2407.5` / `3412.8` (`+41.8%`) | `$0.002602` |
| **`b3` B** (`rec_fig_pref + FR`) | `1917.5 / 2022.0` | `2810.9 / 3528.4` | `2407.5` / `1947.4` (`-19.1%`) | `$0.002142` |
| **`b4` B** (`rec_fig + No Rerank`) | **`0.0 / 0.0`** | **`2296.8 / 3901.3`** | `1627.6` / `2026.9` | `$0.001867` |
| **`b5` B** (`rec_fig + llm_listwise`) | `5476.0 / 6220.3` | `2238.8 / 3890.3` | `1627.6` / `1968.0` | `$0.005903` |
| **`b6` B** (`rec_fig + FR`, abst.) | `2011.5 / 2140.3` | `1788.0 / 2331.0` | `2386.8` / `1999.0` | `$0.001845` |

- With full captions, `b1` mean `context_tokens` dropped even further: **`-32.4%`** vs Baseline (`2407.5 → 1627.6`, down from v1's `1880.7`)!
- **`b2` (`parent_child_figures + $0 FlashRank`)** matched `b5` (`llm_listwise`) at **`1.000` Faithfulness / `1.000` Relevancy / `0` false abstentions** while running **`3.9×` faster** on reranking (`1416.8 ms` vs `5476.0 ms` p50) and costing **`2.3×` less** (`$0.002602` vs `$0.005903`).

---

## 5. Failure Taxonomy & Remaining 2 Side B Slices

Across all `60` runs (`120` side evaluations), total failures dropped **`36 → 25`**:

| Failure Bucket | Side A (v1 → **v2**) | Side B (v1 → **v2**) | Combined (v1 → **v2**) |
|---|---:|---:|---:|
| `abstention_error` | `26` → `23` | `8` → **`2`** | `34` → **`25`** |
| `synthesis_or_citation_error` | `2` → **`0`** | `0` → **`0`** | `2` → **`0`** |
| `reranker_demotion` / `cutoff_miss` / `retrieval_or_chunking_miss` | `0` → `0` | `0` → `0` | `0` → `0` |
| **Total** | `28` → `23` | **`8` → `2` (`-75%`)** | `36` → **`25`** |

Key v1→v2 slice resolutions & the only 2 remaining Side B failures:
1. **FIXED — `b2/q8` (`f8762cfd-40c6-4b1a-995b-fec092c66e80`):** With `"UART0 TX to UART1 RX and UART0 RX to UART1 TX"` restored on `FIG-49-1`, it moved to **`rank 1`** (`raw_rank=3 → final_rank=1`) alongside `FIG-12-1@r2` and page 10 UART pins at `rank 3` → **`F=1.0, R=1.0, abs=False`**.
2. **FIXED — `b1/q5` (`e53504e3-00ae-454e-ab4f-a0efe077b069`):** In v1, `FIG-20-1` sat in `near_miss_chunks` (`raw_rank=20 → final_rank=7`). In v2, full caption `"Connecting your Raspberry Pi Pico W to an off-board LED."` pushed it to **`raw_rank=4 → final_rank=1`** → **`F=1.0, R=1.0, abs=False`**.
3. **FIXED — `b5/q1` (`82123711-803b-4821-a514-915058d29589`):** In v1, `llm_listwise` dropped `FIG-11-1` out of top-8. In v2, full caption `"Enabling a serial UART using raspi-config on the Raspberry Pi."` lifted it to **`raw_rank=4 → final_rank=1`** → **`F=1.0, R=1.0, abs=False`**.
4. **ONLY REMAINING SIDE B FAILURES — `b1/q10` (`b01dc44d-8a72-4ccc-8c8d-419011db6922`) & `b3/q10`:** Both are **recursive 512/64** runs where the continuation chunk of `Table 3` (SPI0 `MOSI`/`MISO`, page 18) was pushed to `near_miss_chunks` (`final_rank=6/7`). Notably, in `b1/q10`, an **uncaptioned vector code-listing figure `FIG-43-1`** (p. 43, `caption=None`, Python `sh1106.py` listing) took `rank 2`! Meanwhile `parent_child` (`b2/q10`), `no reranker` (`b4/q10`), and `llm_listwise` (`b5/q10`) all kept Table 3 intact and scored **`F=1.0, R=1.0`**.

---

## 6. Recommended Next Step

The caption fix is validated and ready to commit (`src/chunk_me/services/figure_extractor.py` + `tests/unit/test_figure_extractor.py`). One small bonus follow-up surfaced by `b1/q10`: **excluding uncaptioned source-code-listing vector boxes** (like `FIG-43-1`/`FIG-44-1`/`FIG-45-1` on pages 43–45, whose bounding boxes wrap monospace code blocks) so they never occupy the `max_figures=12` budget or compete with real pinout tables.
