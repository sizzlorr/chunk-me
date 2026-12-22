# Experiment Conclusions: KV v2 Apples-to-Apples Re-Run on Original 16-Question Suite (`2026-12-22-kv-v2-original-benchmark`)

- **Date:** `2026-12-22`
- **Slug:** `kv-v2-original-benchmark`
- **Document:** `US-THE-EMPLOYMENT-SITUATION-NOV-2026.pdf` (39 pages, 32 Markdown pipe tables, 816 dot-leader lines; SHA-256 `85892784...5ca6`)
- **Reused Indexes:** `baseline` (`d8adb616-6fb9-48e2-800f-545c2c08c2c1`, raw Markdown) and `recursive_norm_kv_v2` (`cc97f96c-1eb5-4f8b-9f10-ddf2ae5beaea`, 330 chunks built with KV v2 + dot-leader normalization)
- **Models & Reranker:** `openai/gpt-4.1-mini` (generator & judge via OpenRouter); `openai/text-embedding-3-small` (768 dims); FlashRank ONNX (`ms-marco-MiniLM-L-12-v2`, `$0` inference cost)
- **Executed:** `16 / 16` Arena queries (`0` skipped, `0` evaluator fallbacks, `0` streaming errors, `halted_by_budget=False`), total spend **`$0.039775`** (vs `$0.0704–$0.16768` dry-run estimate; `$0.25` approved cap)

---

## 1. Hypothesis Verdicts (vs. `goal.md` Criteria)

**Bottom Line: Strongly Supported — `KV v2` + `$0` local ONNX FlashRank matches or beats `KV v1 + llm_listwise` (`gpt-4.1-mini`) on the exact same 16-question benchmark.**

| Criterion (`goal.md`) | Verdict | Observed Result |
|---|---|---|
| **1. Table A-5 Header Fix (`q3`)** | **Passed** | Zero 2025/2026 column swap. Run `a31c042c-8c9f-46e4-a96a-622536b22de4` reported Nov. 2025 (`3.4% / 3.5% / 2.5%`) and Nov. 2026 (`3.2% / 3.3% / 2.7%`) verbatim from composite headers `Total (Nov. 2025)` / `Total (Nov. 2026)` with `faithfulness=1.0`, `answer_relevancy=1.0`, `citation_accuracy=1.0`. |
| **2. Retrieval Gain Over `KV v1` (`b3-dot-norm-kv`)** | **Passed (Decisive)** | `Hit@5` jumped **`0.7857 -> 1.0000`** (`+0.2143`, `14/14`) and `Recall@5` jumped **`0.7268 -> 0.9143`** (`+0.1875`), **exactly matching `KV v1 + llm_listwise`**. |
| **3. Abstention Safety (`q15–q16`)** | **Passed** | `100%` (`2/2`) abstention pass rate with `faithfulness=1.0` on both Side A and Side B. |
| **4. No Prose Regression (`q13–q14`)** | **Passed** | Both FAQ (`q13`, `2/2` facts) and Technical Note (`q14`, `3/3` facts) negative controls scored `F=1.0, R=1.0, abs=False`. |

---

## 2. Answerable & Abstention Results Table

Source: [analysis_summary.json](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/experiments/2026-12-22-kv-v2-original-benchmark/runs/analysis_summary.json)

### Head-to-Head (`b1-baseline-vs-kv-v2`, 14 answerable + 2 abstention)

| Metric | Side A: Clean Baseline (`Raw MD + FR`) | Side B: `KV v2 + Norm + FR` | Delta (`B - A`) |
|---|---:|---:|---:|
| **Wins (A / B / Tie)** *(14 answerable)* | `1` | **`8`** | `5` ties |
| **Hit@5** | `0.6429` | **`1.0000`** | **`+0.3571`** |
| **Recall@5** | `0.3321` | **`0.9143`** | **`+0.5822`** |
| **Mean Faithfulness** | `0.9286` | **`1.0000`** | **`+0.0714`** |
| **Mean Answer Relevancy** | `0.4571` | **`0.9214`** | **`+0.4643`** |
| **Mean Citation Accuracy** | `0.9286` | **`1.0000`** | **`+0.0714`** |
| **Invalid Citations** | `0` | `0` | `0` |
| **False Abstentions** | `8 / 14` | **`2 / 14`**\* | **`-6`** |
| **Abstention Pass Rate (`q15–q16`)** | `1.00` (`2/2`) | `1.00` (`2/2`) | `0.00` |

*\*Judge audit note: `q4` (`3876a5c7-254a-445c-b2d5-ab9777ecea2d`) was flagged `abstained=True` (`R=0.45`) by `gpt-4.1-mini`, but `response_b` actually printed all three requested values (`42.2`, `43.1`, `43.2 [3]`). So only `q12` was a genuine partial abstention (`1/14`). See Section 4.*

### Apples-to-Apples 4-Way Comparison (Exact Same Original 16-Question Suite)

All four rows evaluated on the identical `Recursive 512/64` chunker, `openai/gpt-4.1-mini` generator/judge, and exact `q1–q16` suite:

| Metric | Baseline (`Raw MD + FR`)<br>`kv-v2-orig/b1` A *(ref: `dot-leaders/b3` A)* | `KV v1 + FR`<br>`dot-leaders/b3` B *(ref: `kv-reranker/b2` A)* | `KV v1 + llm_listwise`<br>`kv-reranker/b2` B | **`KV v2 + FR`**<br>`kv-v2-orig/b1` B |
|---|---:|---:|---:|---:|
| **Hit@5** | `0.6429` *(`0.6429`)* | `0.7857` *(`0.7857`)* | **`1.0000`** | **`1.0000`** |
| **Recall@5** | `0.3321` *(`0.3321`)* | `0.7268` *(`0.7268`)* | **`0.9143`** | **`0.9143`** |
| **Mean Faithfulness** | `0.9286` *(`0.8393`)* | `0.9679` *(`0.9286`)* | `0.9714` | **`1.0000`** |
| **Mean Answer Relevancy** | `0.4571` *(`0.4821`)* | `0.7393` *(`0.7393`)* | `0.8714` | **`0.9214`** |
| **Mean Citation Accuracy** | `0.9286` *(`0.8571`)* | **`1.0000`** *(`0.9286`)* | **`1.0000`** | **`1.0000`** |
| **False Abstentions** | `8/14` *(`7/14`)* | `4/14` *(`4/14`)* | **`2/14`** | **`2/14`**\* |
| **Abstention Pass (`q15–q16`)** | `1.00` (`2/2`) | `1.00` (`2/2`) | `1.00` (`2/2`) | `1.00` (`2/2`) |
| **Rerank Cost / Query** | `$0.00` | `$0.00` | `~$0.0048` | **`$0.00`** |
| **Rerank p50 / p95 (`ms`)** | `1632.8 / 1807.2` | `1642.1 / 2005.2` | `7398.9 / 9319.6` | **`1606.6 / 1804.5`** |

---

## 3. Latency, Context Tokens & Cost Trade-Off

| Side | `embed_ms` p50 / p95 | `db_search_ms` p50 / p95 | `rerank_ms` p50 / p95 | `ttft_ms` p50 / p95 | `total_ms` p50 / p95 | Mean `context_tokens` | Batch Cost |
|---|---:|---:|---:|---:|---:|---:|---:|
| **A (`Baseline Raw MD + FR`)** | `6.71 / 15.98` | `132.44 / 501.84` | `1632.75 / 1807.15` | `767.32 / 1551.25` | `3029.14 / 6275.66` | `2435.0` | `$0.039775` |
| **B (`KV v2 + Norm + FR`)** | `4.79 / 10.90` | `220.89 / 649.18` | **`1606.58 / 1804.48`** | `805.93 / 1147.43` | **`2510.94 / 5995.85`** | **`2132.9` (`-12.4%`)** | ↑ shared |

- Compared with `KV v1 + llm_listwise` (`rerank_ms` p50 `7398.9 ms` / p95 `9319.6 ms`, `+$0.0048/query`), **`KV v2 + FlashRank`** saves **`5.79 s` p50 / `7.52 s` p95** of rerank latency before streaming starts and **`100%`** of rerank API cost.
- Query-time `context_tokens` dropped **`-12.4%`** (`2435.0 -> 2132.9`) vs clean Baseline (`-5.2%` vs `KV v1`'s `2250.9`), and p50 generation `total_ms` improved by `-518.2 ms` (`3029.1 -> 2510.9 ms`). *(Note: `embed_ms` was `~5–7 ms` due to cached query embeddings.)*

---

## 4. Root-Cause 5-Bucket Failure Breakdown

Across all `16` runs (`32` side evaluations), `analysis_summary.json` recorded **`11` total side failures** (`9` on Side A Baseline, **`2` on Side B `KV v2`**):

| Failure Bucket | Side A (`Baseline Raw MD`) | Side B (`KV v2 + Norm`) | Combined |
|---|---:|---:|---:|
| `abstention_error` *(false refusals / judge flag)* | 3 | 2 | **5** |
| `retrieval_or_chunking_miss` | 4 | **0** | **4** |
| `cutoff_miss` | 1 | **0** | **1** |
| `synthesis_or_citation_error` | 1 | **0** | **1** |
| `reranker_demotion` | 0 | **0** | **0** |
| **Total** | **9** | **2** | **11** |

Concrete failure & judge-audit slices:
1. **Cross-Table Multi-Hop Miss (`q12`, Run `d203e294-74be-40fd-8996-e33690d20c1e`, Side B -> `abstention_error`, `F=1.0, R=0.45`, winner=`a`):** The only genuine Side B miss (and the single query where Side A won). Asked to combine `Summary Table B` (`page=5`) and `Table B-2` (`page=32`), FlashRank filled top-5 with `page=29` (`chunk_index=225`, `raw_rank=15 -> final_rank=1`), `Table B-6` (`page=36`, `raw_rank=1,3 -> 2,3`), and `Table B-4` (`page=34`, `raw_rank=11,5 -> 4,5`). As a result, `KV v2` reported `-12.6k` for transportation & warehousing but lacked `Table B-2` average weekly hours for construction (`39.5`), honestly abstaining on that field.
2. **Judge False-Negative on `q4` (Run `3876a5c7-254a-445c-b2d5-ab9777ecea2d`, Side B -> `abstention_error`, `F=1.0, R=0.45`):** The judge claimed `response_b` omitted October 2026, yet `response_b` literally reads: `- November 2025: 42.2 hours / - October 2026: 43.1 hours / - November 2026: 43.2 hours [3]`. All `3/3` expected facts were retrieved (`page=32` at ranks `1, 3, 4`) and answered accurately.
3. **Judge Leniency Note on `q10` (Run `e52ce819-14e4-44be-a5bb-d27add4db792`, Side B):** `KV v2` retrieved all 5 top chunks from `page=30` (`Table B-1`), accurately answered `Commercial banking` (`1,344.7`, `-1.2`), and cited the parent row `Credit intermediation and related activities (overall)` (`1,767.8`, `0.2`) instead of the sibling sub-row `Activities related to credit intermediation` (`264.7`, `-4.4`; `2/4` expected facts matched). The judge still scored `F=1.0, R=1.0`.
4. **Baseline Hallucination Eliminated (`q6`, Run `9f30d25a-3b7d-46d4-b6c1-ab4504ee45de`, Side A -> `synthesis_or_citation_error`, `F=0.0, R=0.0`):** Baseline fabricated `853.6k` / `854.3k` (`+0.7k`) for chemical manufacturing, whereas `KV v2` retrieved `page=28` in 4 of top-5 slots (`3/3` facts) and answered `906.6` / `907.9` / `+1.3` (`F=1.0, R=1.0`).
5. **Table A-5 Composite Header Verification (`q3`, Run `a31c042c-8c9f-46e4-a96a-622536b22de4`, Side B):** Delivered 5/5 chunks from `page=16`, with `Sub-section: VETERANS, 18 years and over` and composite keys `Total (Nov. 2025): 3.4 | Total (Nov. 2026): 3.2 | Men (Nov. 2025): 3.5 | Men (Nov. 2026): 3.3 | Women (Nov. 2025): 2.5 | Women (Nov. 2026): 2.7` at `final_rank=3` (`F=1.0, R=1.0, Cit=1.0`).

---

## 5. Recommended Next Experiment

With single-table lookup and 2-row header parsing solved at `$0` rerank cost (`Hit@5=1.00`, `Recall@5=0.9143`, `Faithfulness=1.00`), the only genuine remaining miss across both the original 16Q suite (`q12`: `Table B` + `Table B-2`) and the 10Q stress suite (`q8`: `Table B-3` + `Table B-4`) is **cross-table multi-subquery crowding** where one table saturates top-5 slots. A targeted follow-up should test **table-diversified retrieval or `top_k=8` / query decomposition** specifically on multi-table synthesis queries.
