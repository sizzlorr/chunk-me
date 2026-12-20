# Experiment Conclusions: KV Table Reranker Ablation (`2026-12-18-kv-reranker-ablation`)

- **Slug:** `kv-reranker-ablation`
- **Document:** `US-THE-EMPLOYMENT-SITUATION-NOV-2026.pdf` (reusing cached `recursive_norm_kv` index: `226` chunks, `89,766` embed tokens)
- **Control Index:** `recursive_norm_kv` (`recursive 512/64`, `normalize_dot_leaders=true`, `table_format="key_value"`, `openai/text-embedding-3-small`)
- **Models:** `openai/gpt-4.1-mini` (generator, judge, and `llm_listwise` reranker via OpenRouter)
- **Executed:** `32 / 32` Arena queries (`0` skipped, `halted_by_budget=False`, `0` evaluator fallbacks, `0` rerank timeouts), total spend **`$0.157009`** (vs `$0.1535–$0.3610` dry-run estimate; `$0.75` approved cap)

---

## 1. Hypothesis Verdicts

**Direct Answer to User Question:** **Yes — ONNX FlashRank (`ms-marco-MiniLM-L-12-v2`) still interferes with dense KV-compressed tabular queries**, even after dot leaders are stripped and table headers are repeated on every row. However, simply disabling reranking (`No Reranker`) trades one set of errors for another, whereas replacing ONNX FlashRank with a table-aware **`llm_listwise`** reranker resolves the interference cleanly.

| Hypothesis | Batch | Verdict | Summary Against `goal.md` Criteria |
|---|---|---|---|
| **H4a:** Disabling ONNX FlashRank (`use_reranker=false`) on KV chunks reveals whether FlashRank still demotes dense KV rows | `b1-kv-no-rerank` | **Supported (Mixed Trade-off)** | Removing FlashRank beat `KV + FlashRank` **`2A / 3B / 9T`**, cut failures **`5 -> 3`**, improved `Hit@5` (`0.7857 -> 0.8571`), `faithfulness` (`0.9286 -> 1.0000`), and `relevancy` (`0.7786 -> 0.8107`), and rescued FlashRank demotions on `q10` (`0.0 -> 0.6`) and `q11` (`0.625 -> 1.0`). However, raw RRF regressed on `q8` (`1.0 -> 0.2`, `Rel 1.0 -> 0.1`) and `q3` (`Rec@5 1.0 -> 0.2`), dropping overall `Recall@5` (`0.7268 -> 0.6679`). |
| **H4b:** Replacing ONNX FlashRank with `llm_listwise` (`openai/gpt-4.1-mini`) eliminates tabular interference while preserving cross-table ranking | `b2-kv-llm-listwise` | **Supported (Clear Winner)** | **`KV + llm_listwise`** beat `KV + FlashRank` **`1A / 4B / 9T`**, cut total failures **`5 -> 2`** with **`0` retrieval misses** (`3 -> 0`), achieved **`Hit@5 = 1.0000` (`14/14`)** and **`Recall@5 = 0.9143` (`+0.1875`)**, lifted `faithfulness` (`0.9286 -> 0.9714`), `relevancy` (`0.7393 -> 0.8714`), and `citation_accuracy` (`0.9286 -> 1.0000`), and cut `false_abstentions` (`4 -> 2`), with zero regression on `q13–q14` or `q15–q16`. |

---

## 2. Answerable & Abstention Results Table

Source: [analysis_summary.json](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/experiments/2026-12-18-kv-reranker-ablation/runs/analysis_summary.json)

| Metric | `b1-kv-no-rerank`<br>`KV + FlashRank` -> `KV + No Reranker` | `b2-kv-llm-listwise`<br>`KV + FlashRank` -> `KV + LLM Listwise` |
|---|---:|---:|
| **Wins (A / B / Tie)** *(14 answerable)* | `2 / 3 / 9` | **`1 / 4 / 9`** |
| **Hit@5** | `0.7857 -> 0.8571` | `0.7857 ->` **`1.0000`** |
| **Recall@5** | `0.7268 -> 0.6679` | `0.7268 ->` **`0.9143`** |
| **Mean Faithfulness** | `0.9286 -> 1.0000` | `0.9286 -> 0.9714` |
| **Mean Answer Relevancy** | `0.7786 -> 0.8107` | `0.7393 ->` **`0.8714`** |
| **Mean Citation Accuracy** | `1.0000 -> 1.0000` | `0.9286 ->` **`1.0000`** |
| **Invalid Citations (A / B)** | `0 / 0` | `0 / 0` |
| **False Abstentions (A -> B)** | `4 -> 3` | `4 ->` **`2`** |
| **Abstention Pass Rate (`q15–q16`)** | `1.00 -> 1.00` (`2/2`) | `1.00 -> 1.00` (`2/2`) |

### Stratum Breakdown (`Recall@5` & Wins)

| Stratum (Questions) | `b1`: `KV + FlashRank` -> `KV + No Rerank` | `b2`: `KV + FlashRank` -> `KV + LLM Listwise` |
|---|---|---|
| **Heavy Dot-Leader Cell (`q1–q4`)** | `Rec@5: 1.000 -> 0.800` (`0A/0B/4T`) | `Rec@5: 1.000 -> 1.000` (`0A/1B/3T`) |
| **Deep-Table Tail Row (`q5–q7`)** | `Rec@5: 0.250 -> 0.250` (`1A/1B/1T`) | **`Rec@5: 0.250 -> 0.667`** (`1A/1B/1T`) |
| **Prose-vs-Table Distractor (`q8–q10`)** | `Rec@5: 0.667 -> 0.600` (`1A/1B/1T`) | **`Rec@5: 0.667 -> 1.000`** (`0A/1B/2T`, `Rel 0.700 -> 1.000`) |
| **Multi-Row / Cross-Table (`q11–q12`)** | `Rec@5: 0.713 -> 0.800` (`0A/1B/1T`) | **`Rec@5: 0.713 -> 0.900`** (`0A/1B/1T`) |
| **Clean-Prose Control (`q13–q14`)** | `Rec@5: 1.000 -> 1.000` (`0A/0B/2T`) | `Rec@5: 1.000 -> 1.000` (`0A/0B/2T`) |

---

## 3. Latency & Cost Trade-off

| Batch | Total Cost (USD) | Rerank Cost Side B (USD) | Side A p50 / p95 `rerank_ms` | Side B p50 / p95 `rerank_ms` | Side A / B p50 `total_ms` |
|---|---:|---:|---:|---:|---:|
| `b1-kv-no-rerank` | `$0.040306` | `$0.000000` | `1031.7 / 1318.3` | `0.0 / 0.0` | `1792.5 / 2081.3` |
| `b2-kv-llm-listwise` | `$0.116703` | **`$0.076834`** (`~$0.0048/q`) | `1010.9 / 1098.6` | **`7398.9 / 9319.6`** | `1664.4 / 2124.3` |
| **Total (32 runs)** | **`$0.157009`** | — | — | — | — |

- **Trade-off Summary:** `llm_listwise` (`openai/gpt-4.1-mini`) delivers **`100% Hit@5`** and **`91.4% Recall@5`** on KV tables with `0` timeouts, at a cost of **`+$0.0048/query`** and **`~7.4s` p50 (`9.3s` p95) added rerank latency** before streaming starts (note `total_ms` in `metrics` reflects stream generation duration after `ttft` starts, so end-to-end wall time increases by `~6.4s` over FlashRank's `~1.0s`).

---

## 4. Root-Cause Failure Breakdown

Across all 32 runs (`64` side evaluations), `analysis_summary.json` recorded **`15` total side failures** (`10` on Side A `KV + FlashRank`, `5` on Side B treatments):

| Failure Bucket | Side A (`KV + FlashRank`) | Side B (`No Rerank` + `LLM Listwise`) | Combined |
|---|---:|---:|---:|
| `abstention_error` *(false refusals on answerable Qs)* | 4 | 4 (`2` in `b1`, `2` in `b2`) | **8** |
| `retrieval_or_chunking_miss` | 6 (`3` in `b1`, `3` in `b2`) | 1 (`1` in `b1`, **`0` in `b2`**) | **7** |
| `reranker_demotion` | 0 | 0 | **0** |
| `cutoff_miss` | 0 | 0 | **0** |
| `synthesis_or_citation_error` | 0 | 0 | **0** |
| **Total** | **10** | **5** (`3` in `b1`, **`2` in `b2`**) | **15** |

### Concrete Failure & Rescue Slices
1. **ONNX FlashRank Demoting Dense KV Rows (`q10`, `q7`, `q11`):**
   - `b1-kv-no-rerank / q10` (`run=f90b0727-53a8-47d2-b6b4-43c22feb798e`) & `b2-kv-llm-listwise / q10` (`run=d540497d-c329-4b18-a38d-063b499e7359`): Commercial banking KV chunks on Page 30 ranked **`raw_rank=2`** and **`raw_rank=9`** in hybrid RRF. ONNX FlashRank demoted both out of top-5 in favor of Page 1 (`raw_rank=4 -> 1`), Page 5 (`raw_rank=3 -> 2`), and Table B-6 on Page 36 (`raw_rank=12, 10, 8 -> 3, 4, 5`), forcing Side A to falsely abstain (`Rel=0.1`). Both `No Reranker` (`Rec@5=0.6`, `Rel=1.0`) and `llm_listwise` (`Rec@5=1.0`, `Rel=1.0`, ranking Page 30 at `1` & `2`) eliminated the miss.
   - `b2-kv-llm-listwise / q7` (`run=2491b991-ad32-4ad1-b568-7cb61456cc56`): Page 30 (`Ambulatory health care services`) sat at **`raw_rank=8`** in RRF. ONNX FlashRank dropped it out of top-5 (`Faith=0.0`), whereas `llm_listwise` promoted it to **`final_rank=1`** (`Rec@5=0.0 -> 1.0`, `Rel=0.6 -> 1.0`).
   - `b1-kv-no-rerank / q11` (`run=f5c6c58d-64db-4edb-8194-a32726a4d81a`): ONNX FlashRank promoted narrative Pages `1` (`raw_rank=9 -> 1`) and `2` (`raw_rank=16 -> 2`, `12 -> 4`) over Summary Table A chunks (`raw_rank=2, 3`), cutting `Recall@5` from `1.0` (`No Reranker` and `llm_listwise`) to `0.625` (`Rel=0.45 -> 1.0`).
2. **Where FlashRank Helped Over Raw RRF (`b1-kv-no-rerank / q8`):**
   - `b1-kv-no-rerank / q8` (`run=fe5b6587-b565-4f15-a4d1-acc0ed94175a`): Without any reranker, `Summary Table B` (`Page 5`) sat at `raw_rank=3`, but the exact `Retail trade` chunk ranked below top-5 (`Rec@5=0.2`, `Rel=0.1`, false abstention). Both `FlashRank` and `llm_listwise` promoted the exact `Retail trade` KV chunk (`Rec@5=1.0`, `Rel=1.0`).
3. **Remaining Two Failures in `b2-kv-llm-listwise` (`q6`, `q12`):**
   - `b2-kv-llm-listwise / q6` (`run=d0524579-9eb6-4fbc-8656-6414ae7342d2`): `Chemical manufacturing` (Page 28) still had `raw_rank > 20` in first-stage hybrid RRF, so it never entered the 20-candidate rerank pool (`abstention_error`, `Rel=0.1` on both sides).
   - `b2-kv-llm-listwise / q12` (`run=73249148-491b-4d3a-938e-cecd0510148f`): Both sides achieved `Rec@5=0.8` and `Faith=1.0`, but the `Transportation and warehousing` row of `Summary Table B` remained in a separate KV chunk outside top-5 (`Rel=0.45`). *(Note: `q5` Side A beat Side B `1.0` vs `0.8` due to an exact table-period number mix-up in `b2/q5`, `run=054c60cb-b5a3-429a-8f89-185d71906598`, tied to the two-row header issue on Table A-5 noted in Round 1.)*

---

## 5. Recommended Next Experiment

1. **Expand First-Stage Pool + Faster/Cheaper LLM Listwise Reranker (`q6` & Latency Optimization):**
   - Test `llm_reranker_model="qwen/qwen3.7-flash"` or `"gemini-3.5-flash-lite"` (to cut `llm_listwise` `7.4s` rerank latency and `$0.0048/query` cost by ~3–10x) alongside `candidate_multiplier=6`, `rerank_pool_size=30` (to pull `q6` `Chemical manufacturing` into the rerank pool) and the two-row Markdown header fix in `table_compressor.py`.
