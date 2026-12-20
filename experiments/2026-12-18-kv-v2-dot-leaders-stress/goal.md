# Experiment Goal: KV v2 + Dot-Leader Stress Benchmark

- **Date:** `2026-12-18`
- **Slug:** `kv-v2-dot-leaders-stress`
- **Document:** `../../data-tests/tests-src/US-THE-EMPLOYMENT-SITUATION-NOV-2026.pdf` (39 pages, 32 statistical PDF tables, 816 dot-leader lines)
- **Generator & Judge Model:** `openai/gpt-4.1-mini` (via OpenRouter)
- **Embedding Provider:** `openrouter` (`openai/text-embedding-3-small`, 768 dims)
- **Reranker:** FlashRank ONNX (`ms-marco-MiniLM-L-12-v2`, `$0` inference cost)

## 1. Background & Motivation

Two earlier benchmarks on this BLS Employment Situation report established:
1. [`dot-leaders-tables`](../2026-12-18-dot-leaders-tables/conclusions.md) (`48` runs): Combining `normalize_dot_leaders=true` with `table_format="key_value"` (`KV v1`) improved clean baseline `composite` from `0.483` to `0.731` (`+24.8` pts) and cut judge misses from `23` to `17`, yet two ingestion defects capped performance and misattributed scores.
2. [`kv-reranker-ablation`](../2026-12-18-kv-reranker-ablation/conclusions.md) (`32` runs) + root-cause post-mortem (`Case #6` & `Case #7` in `docs/ENGINEERING_CHALLENGES.md`):
   - **Merged 2-row headers & `<br>` tokens (`Case #6`):** Positional placeholders (`Col3`, `Col5`) and `<br>` fragments caused year/demographic swaps on `Table A-5`.
   - **Orphaned sub-section headers (`Case #7`):** Splitting `512`-token KV chunks detached `**NONVETERANS, 18 years and over**` from its `Unemployed: 5,864` / `3.7%` rows.

With `KV v2` deployed (`table_compressor.py` + `kv_tables.py`: `<br>` sanitization, 2-row header flattening, orphan sub-section header prevention & active `Sub-section:` propagation), this experiment measures two next-order questions on a harder 10-question stress suite (`q1`–`q10`).

## 2. Hypotheses

### H5 — Isolated Dot-Leader Normalization Inside KV v2 (`b1-kv-v2-dot-leaders-ablation`)
Does `normalize_dot_leaders=true` still materially help retrieval, FlashRank WordPiece capacity (`512` tokens), and token economy once `KV v2` already repeats composite column headers on every row?
- **Side A (`recursive_kv_raw_dots`):** `recursive (512/64)`, `table_format="key_value"`, `normalize_dot_leaders=false` (`373` chunks / `144,394` embed tokens, `816` raw dot-leader lines).
- **Side B (`recursive_kv_norm_dots`):** `recursive (512/64)`, `table_format="key_value"`, `normalize_dot_leaders=true` (`330` chunks / `129,013` embed tokens, `0` dot-leader lines).
- *Note on `baseline_warnings`:* Because `b1-kv-v2-dot-leaders-ablation` is an internal ablation starting from `recursive_kv_raw_dots` (`table_format="key_value"`) rather than `shared.baseline_index` (`baseline`), `rag_bench.py validate` emits expected advisory `baseline_warnings` on Side A, balanced by the clean baseline comparison in `b2`.

### H6 — Clean Baseline vs Full `$0`-Reranker Stack (`b2-baseline-vs-pc-kv-v2-norm`)
Does upgrading from fixed `recursive (512/64)` to `parent_child (1200/256, child_overlap=32)` + `KV v2` + `normalize_dot_leaders=true` with `rerank_target="child"` and `hydrate_parents=true` push FlashRank (`ms-marco-MiniLM-L-12-v2`) past `512`-token chunk fragmentation and beat clean `baseline` across multi-column, tail-row, continued-table, and cross-table synthesis stress queries?
- **Side A (`baseline`):** Clean `recursive (512/64)`, `normalize_dot_leaders=false`, `table_format="markdown"` (`141` chunks).
- **Side B (`pc_kv_norm_dots`):** `parent_child (1200/256, child_overlap=32)`, `normalize_dot_leaders=true`, `table_format="key_value"` (`152` parents / `746` children).

## 3. Stress Suite Design (`10` Questions x `2` Batches = `20` Side-Pairs)

- **Tail & Case #7 Regression (`3`):** `q1` (`Table A-5` NONVETERANS), `q6` (`Table B-1` Chemical manufacturing), `q7` (`Table B-1 Continued` Credit intermediation & banking).
- **Multi-Row/Multi-Column Matrix Comparisons (`3`):** `q2` (`Table A-2` Black or African American), `q3` (`Table A-4` Bachelor's+), `q4` (`Table A-6` Disability 8-metric matrix).
- **Heavy Dot-Leader Fact Lookups (`2`):** `q5` (`Table A-13` Management/Professional), `q9` (`Table B-5` Leisure & hospitality women).
- **Cross-Table Multi-Page Synthesis (`1`):** `q8` (`Table B-3` p.33 + `Table B-4` p.34).
- **Abstention Control (`1`):** `q10` (California/Texas rates & Dec 2026 wages — must abstain `100%`).

## 4. Falsifiable Success Criteria

1. **Case #7 Closure (`q1`):** Both `recursive_kv_norm_dots` and `pc_kv_norm_dots` retrieve `Table A-5` (`page=16`) containing `NONVETERANS` `5,864` / `3.7` in `top-5`, achieving `>= 0.90` faithfulness and `>= 0.90` relevancy.
2. **H5 Dot-Leader Signal (`b1-kv-v2-dot-leaders-ablation`):** `normalize_dot_leaders=true` trims index volume by `~10.7%` (`373 -> 330` chunks) and reduces retrieved `context_tokens` while maintaining or improving `Recall@5`, `Faithfulness`, and `Composite` over `recursive_kv_raw_dots`.
3. **H6 Full-Stack Gain (`b2-baseline-vs-pc-kv-v2-norm`):** `pc_kv_norm_dots` outperforms clean `baseline` by `>= +0.15` average `Composite` on answerable stress queries (`q1`–`q9`), driven by higher `Recall@5` on `q7`/`q8` and zero year/column swaps on `q2`–`q4`.
4. **Abstention Safety (`q10`):** `100%` abstention pass rate across all 4 evaluated configurations.

## 5. Pre-Run Verification Plan (`$0` Generation Spend)

1. Run `rag_bench.py validate` and `rag_bench.py dry-run` to check Pydantic contracts and bound OpenRouter cost (`< $0.30`).
2. Delete stale `KV v1` index (`9dd2808a-4a20-49de-b668-932363d2bf01`, `226` chunks), rebuild the new `KV v2` indexes sequentially, and confirm exact rebuilt counts (`141` / `373` / `330` / `746`).
3. Run zero-LLM-cost `retrieve` probes on `q1` and `q6` across all 4 indexes before requesting `--max-usd` approval for `rag_bench.py run`.
