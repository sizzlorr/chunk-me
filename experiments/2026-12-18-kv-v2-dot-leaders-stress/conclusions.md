# Experiment Conclusions: KV v2 + Dot-Leader Stress Benchmark (`kv-v2-dot-leaders-stress`)

- **Date:** `2026-12-18`
- **Slug:** `kv-v2-dot-leaders-stress`
- **Total Runs Executed:** `20` (`2` batches × `10` queries; `halted_by_budget=False`)
- **Total Spend:** `$0.063105` (well below `$0.50` cap; `b1`: `$0.025708`, `b2`: `$0.037397`)
- **Artifact:** [`runs/analysis_summary.json`](./runs/analysis_summary.json)

---

## 1. Hypothesis Verdicts

### H5 — Isolated Dot-Leader Normalization Inside `KV v2` (`b1-kv-v2-dot-leaders-ablation`): **Null End-to-End Quality Difference (Storage & Token-Packing Win)**
- **Against `goal.md` Criteria:**
  - **Index Volume Reduction (`Target ~10.7%`):** **Passed.** `normalize_dot_leaders=true` reduced `KV v2` index volume by **`11.5%` chunks** (`373 -> 330`) and **`10.7%` embed tokens** (`144,394 -> 129,013`) while improving `Recall@5` slightly from `0.8690` to `0.8829` (`+0.0139`), with `1.0000` `Hit@5`, `1.0000` `Faithfulness`, and `1.0000` `Citation Accuracy` on both sides (`8/9` answerable ties; `0` failures outside shared `q8` partial abstention).
  - **Why End-to-End Quality Tied (`wins A=1 / B=0 / Tie=8`):** Unlike raw Markdown (`dot-leaders-tables`), `KV v2` already injects composite 2-row headers (`Total (Nov. 2026)`) and active `Sub-section:` context on every row group (~340–482 `cl100k` tokens/chunk). As a result, raw dot leaders no longer break FlashRank truncation or cause prose distractors on single-table queries (`q1`–`q7`, `q9` all achieved `F=1.0, R=1.0` on Side A, and `8/9` exact numerical ties with Side B). The single `wins_a=1` (`q1`, `28298563-ec9d-415c-9bc6-ab02fd6c9a86`) reflects judge relevancy variance (`1.0` vs `0.75`) even though Side A and Side B output identical numbers (`5,864` thousand unemployed; `3.7%` total, men, women). Note also that mean retrieved `context_tokens` increased slightly (`2125.5 -> 2196.0`) because normalized chunks pack more substantive rows up to the 512-token ceiling.

### H6 — Clean Baseline vs Full `$0`-Reranker Stack (`b2-baseline-vs-pc-kv-v2-norm`): **Strongly Supported (Landslide Win)**
- **Against `goal.md` Criteria:**
  - **Answer Quality (`Target >= +0.15 Composite`):** **Exceeded (`+0.3445` Composite delta).** Answerable wins: **`0` (Clean Baseline) vs `7` (`Parent-Child 1200/256 + KV v2 + Dot-Leader Norm`)**, `2` ties (`q4`, `q5`), `0` regressions.
  - **Case #7 Closure (`q1` `Table A-5` NONVETERANS):** **Confirmed.** Clean Baseline (`0503d9e5-fb1f-492f-9814-237dea29e486`) falsely abstained (`Recall@5=0.25`, `R=0.10`), whereas all three `KV v2` configurations retrieved page `16` `NONVETERANS` rows (`5,864` / `3.7%`) at `final_rank=1` with `F=1.0000` (`Recall@5=1.0000`).
  - **Retrieval & Hallucination Guard:** `Hit@5` jumped `0.6667 -> 1.0000` (`+33.3` pts), `Recall@5` jumped `0.4083 -> 0.9028` (`+49.45` pts, `2.21×`), `Faithfulness` rose `0.8444 -> 1.0000` (eliminating Baseline hallucinations on `q6` `F=0.0` and `q2` `F=0.6`), `Answer Relevancy` jumped `0.4000 -> 0.9333` (`+53.33` pts), and false abstentions fell from **`6` (`66.7%` of answerable queries) to `0` (`0%`)**.
  - **Abstention Control (`q10`):** **Passed (`100%`)** across all 4 configurations (`pass_rate=1.0/1.0`, `F=1.0/1.0` in both `b1` and `b2`).

---

## 2. Answerable & Abstention Results

### Batch 1 — `b1-kv-v2-dot-leaders-ablation` (Recursive `512/64 + KV v2`: Raw Dots vs Normalized Dots)
| Metric | Side A (`KV v2 Raw Dots`) | Side B (`KV v2 Norm Dots`) | Delta (`B - A`) |
| :--- | :---: | :---: | :---: |
| Answerable Queries (`q1`–`q9`) | `9` | `9` | — |
| Wins / Losses / Ties (`A/B/Tie`) | `1` win | `0` wins | `8` ties |
| Mean Faithfulness | `1.0000` | `1.0000` | `0.0000` |
| Mean Answer Relevancy | `0.9389` | `0.9111` | `-0.0278` |
| Composite (`(F + R) / 2`) | `0.9695` | `0.9556` | `-0.0139` |
| Mean Citation Accuracy | `1.0000` | `1.0000` | `0.0000` |
| Invalid Citations | `0` | `0` | `0` |
| False Abstentions | `1` (`q8`) | `1` (`q8`) | `0` |
| `Hit@5` | `1.0000` | `1.0000` | `0.0000` |
| `Recall@5` | `0.8690` | `0.8829` | `+0.0139` |
| Abstention Pass Rate (`q10`) | `100.0%` (`1/1`) | `100.0%` (`1/1`) | `0.0%` |

### Batch 2 — `b2-baseline-vs-pc-kv-v2-norm` (Clean Baseline vs `Parent-Child 1200/256 + KV v2 + Norm Dots`)
| Metric | Side A (`Clean Baseline`) | Side B (`PC 1200/256 + KV v2 + Norm`) | Delta (`B - A`) |
| :--- | :---: | :---: | :---: |
| Answerable Queries (`q1`–`q9`) | `9` | `9` | — |
| Wins / Losses / Ties (`A/B/Tie`) | `0` wins | **`7` wins** | `2` ties |
| Mean Faithfulness | `0.8444` | **`1.0000`** | **`+0.1556`** |
| Mean Answer Relevancy | `0.4000` | **`0.9333`** | **`+0.5333`** |
| Composite (`(F + R) / 2`) | `0.6222` | **`0.9667`** | **`+0.3445`** |
| Mean Citation Accuracy | `1.0000` | `1.0000` | `0.0000` |
| Invalid Citations | `0` | `0` | `0` |
| False Abstentions | `6` | **`0`** | **`-6`** |
| `Hit@5` | `0.6667` | **`1.0000`** | **`+0.3333`** |
| `Recall@5` | `0.4083` | **`0.9028`** | **`+0.4945`** |
| Abstention Pass Rate (`q10`) | `100.0%` (`1/1`) | `100.0%` (`1/1`) | `0.0%` |

> **Important Ground-Truth Catch on `q7` (`Table B-1 Continued`):** On `q7` in `b1` (`570c2124-bcce-46f2-b17c-b86b667b5f17`), fixed `512/64` recursive chunking retrieved `Depository credit intermediation` (`1,767.6` / `1,767.8` / `+0.2`) instead of the requested sibling row `Activities related to credit intermediation` (`264.3` / `264.7` / `-4.4`, giving `Recall@5=0.5714`), yet the judge still scored both sides `F=1.0, R=1.0`. By contrast, `Parent-Child 1200/256` (`b2`, Side B, `fe1af10f-3d12-43ab-a61b-8f6d10191098`) achieved **`Recall@5=1.0000`** and delivered exact `264.3` / `264.7` / `-4.4` `[5]` via parent hydration.

---

## 3. Stage Latency & Cost Trade-Off

| Batch | Side | `embed_ms` p50 / p95 | `db_search_ms` p50 / p95 | `rerank_ms` p50 / p95 | `ttft_ms` p50 / p95 | `total_ms` p50 / p95 | Mean `context_tokens` | Batch Cost |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `b1` | A (`KV v2 Raw`) | `513.64 / 899.24` | `153.60 / 306.88` | `1641.21 / 1720.25` | `711.29 / 1020.53` | `3182.39 / 5302.31` | `2125.5` | `$0.025708` |
| `b1` | B (`KV v2 Norm`) | `468.55 / 549.70` | `183.14 / 416.43` | `1648.06 / 1693.10` | `724.07 / 923.07` | `3393.91 / 4615.64` | `2196.0` | ↑ shared |
| `b2` | A (`Baseline MD`) | `3.26 / 12.38` | `169.64 / 234.78` | `1295.84 / 1394.39` | `722.64 / 1035.22` | `2042.07 / 4527.68` | `2439.1` | `$0.037397` |
| `b2` | B (`PC + KV v2`) | `4.13 / 9.76` | `312.88 / 374.37` | **`854.17 / 991.75`** | `837.31 / 1056.64` | `2972.05 / 5990.73` | `5118.4` | ↑ shared |

- **Reranker Speedup from `child`-level Scoring (`256` tokens):** Scoring 256-token child chunks instead of 512-token recursive chunks cut FlashRank ONNX `rerank_ms` by **`34.1%` at p50** (`1295.84 -> 854.17 ms`) and **`48.2%` vs `KV v2` Recursive** (`1648.06 -> 854.17 ms`), fitting cleanly inside FlashRank's `512`-WordPiece ceiling.
- **Context-Window & Cost Trade-Off:** Hydrating `1200`-token parents increased mean retrieved context **`2.10×`** (`2439.1 -> 5118.4` tokens), raising generation + judge batch spend by `$0.0117` across 10 pairs (`$0.0257 -> $0.0374`) and p50 `total_ms` by `+930 ms` (`+45.5%`). (Note: `embed_ms` on `b2` was `~3–4 ms` vs `~469–514 ms` on `b1` due to query-embedding cache hits across repeated questions.)

---

## 4. Root-Cause 5-Bucket Failure Breakdown

- **Side A Total Failures:** `8` (`1` `b1`, `7` `b2`) — `reranker_demotion: 1`, `retrieval_or_chunking_miss: 2`, `synthesis_or_citation_error: 1`, `abstention_error: 4`.
- **Side B Total Failures:** `2` (`1` `b1`, `1` `b2`) — `synthesis_or_citation_error: 1`, `abstention_error: 1`, **`reranker_demotion: 0`, `retrieval_or_chunking_miss: 0`, `cutoff_miss: 0`**.

Representative failure slices from `analysis_summary.json`:
1. **Clean Baseline Hallucination & Tail Loss (`b2 / q6`, Run `b837a034-bec0-4cf6-a8ec-be8f48105867`, Side A -> `synthesis_or_citation_error`, `F=0.0, R=0.65`):** Baseline delivered `chunk_index=99` (`page=28`, `raw_rank=7 -> final_rank=2`) alongside distractor pages `36, 3, 2, 38` (`chunk_index=131`, `raw_rank=20 -> final_rank=1`), missing the exact chemical manufacturing row (`Recall@5=0.5`) and fabricating `"712.2k and 711.7k"` instead of `906.6` / `907.9` / `+1.3` (`pc_kv_norm_dots` scored `F=1.0, R=1.0, Recall@5=1.0`).
2. **Clean Baseline Reranker Demotion (`b2 / q3`, Run `d45ade7d-2aee-49d4-b35e-79ec02b4f429`, Side A -> `reranker_demotion`, `F=1.0, R=0.1`):** Raw hybrid RRF ranked `Table A-4` (`chunk_index=50, page=15`) at **`raw_rank=1`**, yet FlashRank demoted it out of `top-5` to **`final_rank=6`** (`near_miss_chunks`), forcing full false abstention (`Recall@5=0.0`), while `pc_kv_norm_dots` delivered page `15` chunks in positions `1–3` (`Recall@5=1.0, F=1.0, R=1.0`).
3. **Clean Baseline False Comparison (`b2 / q2`, Run `9642be5b-ccb7-4449-ad85-2a58a0b65e2a`, Side A -> `abstention_error`, `F=0.6, R=0.45`):** Baseline missed exact `Table A-2` columns and falsely claimed seasonally adjusted vs not seasonally adjusted values were identical (`Recall@5=0.8` without structured keys), whereas `pc_kv_norm_dots` scored `F=1.0, R=1.0, Recall@5=1.0`.
4. **Clean Baseline Structural Misses (`b2 / q1` Run `0503d9e5...` `abstention_error`, `b2 / q7` Run `fe1af10f...` `retrieval_or_chunking_miss`, `b2 / q9` Run `a26c7278...` `retrieval_or_chunking_miss`):** All three failed retrieval/tail coverage under raw 512/64 Markdown (`R=0.1`, `Recall@5=0.25 / 0.0 / 0.0`) and switched to `1.0 / 1.0` (`q7, q9`) or `1.0 / 0.75` (`q1`) under `pc_kv_norm_dots` (`Recall@5=1.0`).
5. **Residual Cross-Table Competition Bottleneck (`q8` across `b1` & `b2`, Runs `df1043de-32ee-4e34-8ceb-f87830557fa5` & `427a5005-c753-4d9d-98c8-442f6ffa42d7`):**
   - `q8` asked for two separate tables simultaneously: `Table B-3` (page `33`, all-employee dollar earnings in financial activities) + `Table B-4` (page `34`, aggregate hours/payrolls index in utilities).
   - Under `pc_kv_norm_dots` (`b2` Side B -> `synthesis_or_citation_error`, `F=1.0, R=0.65, Recall@5=0.125`), `Table B-4` (pages `34`: chunks `130, 131`, plus near-misses `132, 133`) and **`Table B-9` (`page=39`, production & nonsupervisory employees)** (chunks `149, 148, 150`, near-miss `147`) saturated all top-8 candidate slots, crowding out `Table B-3` (`page=33`) completely!
   - Under `b1` (`recursive 512/64`, Side A & B -> `abstention_error`, `F=1.0, R=0.45`), `Table B-8` (`page=38`) and `Table B-9` (`page=39`) similarly starved `Table B-3` (`page=33`, `chunk_index=324` landed at `near_miss` `final_rank=6` on Side A, absent on Side B).

---

## 5. Recommended Next Experiment

To eliminate the single remaining failure mode seen on `q8` (cross-table multi-subquery crowding where `Table B-4` + `Table B-9` fill all `top_k=5` slots and starve `Table B-3`) while tightening `Parent-Child` context tokens (`5118 -> ~3000` tokens):
- **Hypothesis H7 (`parent-child-budget-vs-hybrid-rerank-top_k`):** Compare `pc_kv_norm_dots` at `top_k=5` vs:
  1. `parent_chunk_size=900` / `child_chunk_size=256` with `top_k=7` (more distinct table coverage per prompt at lower token-per-parent cost), OR
  2. Query-decomposition / table-diversified `top_k=8` (`max_context_tokens=4500`) specifically across multi-table synthesis queries (`category="multi_chunk_synthesis"`) spanning `A`-tables and `B`-tables (`all employees` vs `production & nonsupervisory` distractors).
