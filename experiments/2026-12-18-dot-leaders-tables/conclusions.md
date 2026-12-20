# Experiment Conclusions: Dot Leaders in PDF Tables (`2026-12-18-dot-leaders-tables`)

- **Slug:** `dot-leaders-tables`
- **Document:** `US-THE-EMPLOYMENT-SITUATION-NOV-2026.pdf` (39 pages, 32 Markdown pipe tables, 816 dot-leader lines = 25.19% of raw chars)
- **Models:** `openai/gpt-4.1-mini` (generator & judge via OpenRouter); `openai/text-embedding-3-small` (768 dims via OpenRouter)
- **Executed:** `48 / 48` Arena queries (`0` skipped, `halted_by_budget=False`), total spend **`$0.121935`** (vs `$0.2112–$0.5030` dry-run estimate; `$1.00` approved cap)

---

## 1. Hypothesis Verdicts (vs. `goal.md` Criteria)

| Hypothesis | Batch | Verdict | Summary Against `goal.md` Criteria |
|---|---|---|---|
| **H1:** `normalize_dot_leaders=true` alone improves `Recall@5`, `Hit@5`, and `faithfulness` on `recursive (512/64)` with FlashRank ON | `b1-dot-norm` | **Partially Supported (Retrieval Yes / Generation Inconclusive)** | Retrieval met the `>= +0.10` `Recall@5` target (`0.3321 -> 0.4411`, `+0.1090`; `Hit@5` `0.6429 -> 0.7143`) and lifted `citation_accuracy` (`0.8571 -> 0.9429`). However, answerable win/loss favored baseline slightly (`4A / 3B / 7T`), `avg_relevancy` stayed flat (`0.5571 -> 0.5429`), and `false_abstentions` rose (`7 -> 9`) because stripping dot leaders without repeating table headers still leaves mid-table chunks headerless. |
| **H2:** Dot leaders hurt FlashRank (`512`-token WordPiece limit) more than raw `hybrid_rrf` | `b2-dot-norm-no-rerank` vs `b1-dot-norm` | **Supported (Strong Mechanism Evidence)** | Turning FlashRank **OFF** on raw `baseline` (`b2` Side A vs `b1` Side A) jumped `Hit@5` (`0.6429 -> 0.7857`), `Recall@5` (`0.3321 -> 0.5143`), and `avg_relevancy` (`0.5571 -> 0.6786`), and cut `false_abstentions` (`7 -> 4`). FlashRank on raw dot-leader chunks (`b1`) demoted dense tables on `q3` (`1.0 -> 0.2`), `q10` (`1.0 -> 0.0`), and `q11` (`0.75 -> 0.0`). With FlashRank OFF (`b2`), `normalize_dot_leaders` won **`0A / 3B / 11T`** with higher `avg_faithfulness` (`0.8429 -> 0.9286`) and `avg_relevancy` (`0.6786 -> 0.8179`). |
| **H3:** Combining `normalize_dot_leaders=true` + `table_format="key_value"` delivers the largest quality & recall gains | `b3-dot-norm-kv` | **Supported (Decisive Winner)** | Treatment won **`1A / 7B / 6T`** (effectively `1A / 8B / 5T`, as `q2` hit a `used_fallback=True` programmatic tie despite Side A falsely abstaining and Side B answering `-18.3, 4.1, 11.3` accurately). **`Recall@5` more than doubled (`0.3321 -> 0.7268`, `+0.3947`)**, hitting `1.000` on `heavy_dot_cell` (`q1–q4`). `avg_faithfulness` rose `+0.1286` (`0.8393 -> 0.9679`), `avg_relevancy` rose `+0.2572` (`0.4821 -> 0.7393`), `citation_accuracy` reached `1.0000`, `false_abstentions` fell (`7 -> 4`), and clean-prose + abstention controls stayed `100%`. |

---

## 2. Answerable & Abstention Results Table

Source: [analysis_summary.json](file:///Users/ihorvedmedenko/Documents/Projects/chunk_me/experiments/2026-12-18-dot-leaders-tables/runs/analysis_summary.json)

| Metric | `b1-dot-norm` (FR ON)<br>Base -> Norm | `b2-dot-norm-no-rerank` (FR OFF)<br>Base -> Norm | `b3-dot-norm-kv` (FR ON)<br>Base -> Norm+KV |
|---|---:|---:|---:|
| **Wins (A / B / Tie)** *(14 answerable)* | `4 / 3 / 7` | `0 / 3 / 11` | **`1 / 7 / 6`** |
| **Hit@5** | `0.6429 -> 0.7143` | `0.7857 -> 0.7143` | `0.6429 -> 0.7857` |
| **Recall@5** | `0.3321 -> 0.4411` | `0.5143 -> 0.4393` | **`0.3321 -> 0.7268`** |
| **Mean Faithfulness** | `0.9143 -> 0.9000` | `0.8429 -> 0.9286` | `0.8393 -> 0.9679` |
| **Mean Answer Relevancy** | `0.5571 -> 0.5429` | `0.6786 -> 0.8179` | `0.4821 -> 0.7393` |
| **Mean Citation Accuracy** | `0.8571 -> 0.9429` | `0.9857 -> 0.9286` | `0.8571 -> 1.0000` |
| **Invalid Citations (A / B)** | `0 / 0` | `0 / 0` | `0 / 0` |
| **False Abstentions (A -> B)** | `7 -> 9` | `4 -> 3` | `7 -> 4` |
| **Abstention Pass Rate (`q15–q16`)** | `1.00 -> 1.00` (`2/2`) | `1.00 -> 1.00` (`2/2`) | `1.00 -> 1.00` (`2/2`) |

### Stratum Breakdown (`Recall@5` and Wins)

| Stratum (Questions) | `b1-dot-norm` | `b2-dot-norm-no-rerank` | `b3-dot-norm-kv` |
|---|---|---|---|
| **Heavy Dot-Leader Cell (`q1–q4`)** | `Rec@5: 0.175 -> 0.463` (`2A/0B/2T`) | `Rec@5: 0.375 -> 0.287` (`0A/1B/3T`) | **`Rec@5: 0.175 -> 1.000`** (`0A/2B/2T`*) |
| **Deep-Table Tail Row (`q5–q7`)** | `Rec@5: 0.333 -> 0.333` (`0A/2B/1T`) | `Rec@5: 0.250 -> 0.167` (`0A/1B/2T`) | `Rec@5: 0.333 -> 0.250` (`0A/2B/1T`) |
| **Prose-vs-Table Distractor (`q8–q10`)** | `Rec@5: 0.250 -> 0.400` (`1A/1B/1T`) | `Rec@5: 0.733 -> 0.667` (`0A/1B/2T`) | **`Rec@5: 0.250 -> 0.667`** (`0A/2B/1T`) |
| **Multi-Row / Cross-Table (`q11–q12`)** | `Rec@5: 0.100 -> 0.062` (`1A/0B/1T`) | `Rec@5: 0.375 -> 0.250` (`0A/0B/2T`) | **`Rec@5: 0.100 -> 0.713`** (`1A/1B/0T`) |
| **Clean-Prose Control (`q13–q14`)** | `Rec@5: 1.000 -> 1.000` (`0A/0B/2T`) | `Rec@5: 1.000 -> 1.000` (`0A/0B/2T`) | `Rec@5: 1.000 -> 1.000` (`0A/0B/2T`) |

*\*Includes `b3-dot-norm-kv/q2` programmatic-fallback tie where Side B retrieved `1.00` facts and answered correctly while Side A falsely abstained.*

---

## 3. Latency, Context Tokens & Cost Trade-off

| Batch | Total Cost (USD) | Side A p50 / p95 `total_ms` | Side B p50 / p95 `total_ms` | Side A / B p50 `rerank_ms` | Mean `context_tokens` (A -> B) |
|---|---:|---:|---:|---:|---:|
| `b1-dot-norm` | `$0.040685` | `2612.3 / 5545.5` | `2270.8 / 4632.3` | `1598.1 / 1598.2` | `2435.0 -> 2406.1` (`-1.2%`) |
| `b2-dot-norm-no-rerank` | `$0.041182` | `2156.0 / 8585.4` | `2117.4 / 9375.2` | `0.0 / 0.0` | `2408.8 -> 2410.2` (`+0.1%`) |
| `b3-dot-norm-kv` | `$0.040068` | `2548.8 / 5455.5` | **`1932.9 / 4142.1`** | `1626.9 / 1642.1` | **`2435.0 -> 2250.9` (`-7.6%`)** |
| **Total (48 runs)** | **`$0.121935`** | — | — | — | — |

- **Key Cost/Size Finding:** Although `recursive_norm_kv` expands index storage by `+33.8%` tokens (`67,068 -> 89,766` tokens; `141 -> 226` chunks), **query-time `context_tokens` actually decreased by `7.6%`** (`2435.0 -> 2250.9`), and p50/p95 end-to-end latency improved (`-615.9 ms` p50, `-1,313.4 ms` p95) because concise KV rows produce tighter answers and avoid multi-column Markdown padding.
- **Rerank Cost:** FlashRank adds `~1.60s–1.64s` p50 per query (`$0.00` API cost) vs `0.0ms` in `b2`.

---

## 4. Root-Cause Failure Breakdown

Across all 48 runs (`96` side evaluations), `analysis_summary.json` recorded **`40` total side failures** (`23` on Side A baseline, `17` on Side B treatments):

| Failure Bucket | Side A (Baseline) | Side B (Treatments) | Combined |
|---|---:|---:|---:|
| `retrieval_or_chunking_miss` | 10 | 7 | **17** |
| `abstention_error` *(all false refusals on answerable Qs)* | 5 | 7 | **12** |
| `synthesis_or_citation_error` | 5 | 0 | **5** |
| `cutoff_miss` | 3 | 2 | **5** |
| `reranker_demotion` | 0 | 1 | **1** |
| **Total** | **23** | **17** | **40** |

Note that **Side B treatments reduced `synthesis_or_citation_error` from `5` to `0`** (eliminating hallucinations caused by misaligned/garbled Markdown columns). Concrete failure slices observed in `runs/`:

1. **Headerless / Misaligned Markdown Rows Causing Hallucinations on Baseline (`synthesis_or_citation_error`):**
   - `b2-dot-norm-no-rerank / q2` (Side A, `run=9db1684c-e5ad-41b8-9c1f-fef51c0e7cc3`): `faithfulness=0.0, answer_relevancy=0.0`. Page 5 was delivered at `final_rank=5`, but without the `Temporary help services` row; the model misattributed total nonfarm payroll changes (`+41, +3, +144`) from prose Page 3 (`raw_rank=2`) to temporary help services.
   - `b2-dot-norm-no-rerank / q8` (Side A, `run=eb5a3b17-3e0d-40fa-9008-6baac049700f`): `faithfulness=0.2, answer_relevancy=0.4`. `Page 5` fell into `near_miss_chunks` (`raw_rank=8, final_rank=8`), and Side A fabricated retail trade series using total nonfarm figures; `recursive_norm` (`Side B`) scored `1.0/1.0`.
   - `b1-dot-norm / q6` (Side A, `run=fe9b236e-d453-4d7a-81b7-5a629799b764`) & `b3-dot-norm-kv / q6` (Side A, `run=6d0dce4c-5559-4758-b1a7-a9abf3bd17c4`): `faithfulness=0.0`. Although Page 28 landed at `raw_rank=8 -> final_rank=4`, the chunk split before row 53 (`Chemical manufacturing`), causing Side A to hallucinate `804.7` / `805.3` thousand, whereas Side B honestly abstained (`faith=1.0`).
   - *(Operational note: `b3-dot-norm-kv / q3` Side A, `run=7fac5070-c8bf-4dba-b9a8-5d5bb261f325`, hit 1 transient `"OpenRouter streaming failed:."` error out of 96 side streams; `q3` in `b1-dot-norm` still showed `recursive_norm` winning on `Rec@5` `0.6` vs `0.2`, though Side B misread participation rate `48.6%` before clarifying.)*

2. **Cross-Encoder Demotion & Cutoff Misses (`reranker_demotion` / `cutoff_miss`):**
   - `b1-dot-norm / q7` (Side B, `run=7cce2d68-668e-4cca-89d9-11fb9c983fcf`, `reranker_demotion`): Target Page 30 (`Table B-1 Continued`, `Ambulatory health care services`) ranked **`raw_rank=2` in hybrid RRF**, yet FlashRank demoted it to **`final_rank=8`** in `near_miss_chunks`, elevating Pages `35, 33, 11, 20, 3` into top-5.
   - `b2-dot-norm-no-rerank / q2` (Side B, `run=9db1684c-e5ad-41b8-9c1f-fef51c0e7cc3`, `cutoff_miss`) and `b2-dot-norm-no-rerank / q6` (Side A, `run=c3a12b8a-347e-4395-950e-74a2ee59e3e5`, `cutoff_miss`): Target pages `5` (`r6`) and `28` (`r8`) landed just outside `top_k=5`.

3. **Two Engineering Bugs Uncovered in `table_compressor.py` & Multi-Row Tables:**
   - **Multi-Row Spanning Header Shift (`b3-dot-norm-kv / q3`, Page 16 `Table A-5`):** `_scan_markdown_tables` in `src/chunk_me/services/table_compressor.py` treats only the single line above `|---|---|...|` as column headers. On two-tier BLS headers (`||Total||Men||Women||` followed by `|---|---|...|` and then `|Employment status...|Nov. 2025|Nov. 2026|...`), KV serialization emitted `- Col1: Unemployment rate | Total<br>: <br>3.4 | Col3: 3.2 | Men<br>: 3.5 | Col5: 3.3 | Wom<br>: 2.5 | en<br>: 2.7`. Because the period sub-header row (`Nov. 2025` / `Nov. 2026`) became a regular body row and sat in a different 512-token chunk, the model swapped `Nov. 2025` (`3.4%`) and `Nov. 2026` (`3.2%`).
   - **Deep Sub-Industry Misses (`q6`, `q7`, `q10`) & Cross-Row Split (`b3-dot-norm-kv / q12`):** In `q6` (chemical manufacturing), `q7` (ambulatory health care), and `q10` (commercial banking), 512-token chunks still pack ~10–15 dense KV industry rows without parent-section context or larger retrieval `top_k`, resulting in `Recall@5 = 0.0` across all 3 batches. In `b3-dot-norm-kv / q12` (`faith=0.8`), `Summary Table B` (`Construction: +8`) was retrieved, but the `Transportation and warehousing` row fell outside top-5, causing the model to approximate `+9.8` from `Table B-6` (`production and nonsupervisory employees`).

4. **Evaluator Fallback Artifact (`b3-dot-norm-kv / q2`):**
   - `eval_result.used_fallback=True` fired once (`q2` in `b3-dot-norm-kv`), forcing a `0.75 / 0.75` `tie` even though Side A falsely abstained and Side B retrieved all 4 expected facts (`Recall@5=1.0`) and answered `-18.3, 4.1, 11.3 [4]`.

---

## 5. Recommended Next Experiment

1. **Multi-Header Table Compression + `llm_listwise` Reranker Ablation (`b3` Follow-Up):**
   - **Code Hypothesis:** Fix `_scan_markdown_tables` in `src/chunk_me/services/table_compressor.py` to detect and merge two-row Markdown header blocks (e.g., `Total > Nov. 2025`, `Total > Nov. 2026`) and strip inline `<br>` artifacts inside keys/values so multi-column tables (`Table A-1`, `Table A-5`, `Table B-1`) never lose period labels across chunk splits.
   - **Experiment Matrix:** Compare `baseline` vs `recursive_norm_kv` (`FlashRank`, `top_k=5`) vs `recursive_norm_kv` + `reranker_model="llm_listwise"` (or `top_k=8` / `parent_child` `1200/256` with `hydrate_parents=true`) specifically targeting the `0.0`-recall deep-table queries (`q6`, `q7`, `q10`, `q12`) where FlashRank demoted `Page 30` from `raw_rank=2 -> 8` (`b1/q7`) and narrow 512-token chunks missed single sub-industry rows.
