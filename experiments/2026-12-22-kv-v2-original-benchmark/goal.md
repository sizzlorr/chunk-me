# Experiment Goal: KV v2 Apples-to-Apples Re-Run on Original 16-Question Suite

- **Date:** `2026-12-22`
- **Slug:** `kv-v2-original-benchmark`
- **Document:** `../../data-tests/tests-src/US-THE-EMPLOYMENT-SITUATION-NOV-2026.pdf` (39 pages, 32 Markdown pipe tables, 816 dot-leader lines)
- **Generator & Judge Model:** `openai/gpt-4.1-mini` (via OpenRouter)
- **Embedding Provider:** `openrouter` (`openai/text-embedding-3-small`, 768 dims)
- **Reranker:** FlashRank ONNX (`ms-marco-MiniLM-L-12-v2`, `$0` inference cost)

## 1. Motivation

Two earlier benchmarks used different question sets:
- [`2026-12-18-dot-leaders-tables`](../2026-12-18-dot-leaders-tables/conclusions.md) (`b3-dot-norm-kv`) evaluated **`KV v1`** (`normalize_dot_leaders=true`, `table_format="key_value"`) on the original **16-question suite** (`q1`–`q14` answerable + `q15`–`q16` abstention probes), hitting `Hit@5=0.7857`, `Recall@5=0.7268`, `Faithfulness=0.9679`, `Answer Relevancy=0.7393`, and `4/14` false abstentions.
- [`2026-12-18-kv-reranker-ablation`](../2026-12-18-kv-reranker-ablation/conclusions.md) (`b2-kv-llm-listwise`) evaluated **`KV v1 + llm_listwise`** on that same 16-question suite (`Hit@5=1.0000`, `Recall@5=0.9143`, `Faithfulness=0.9714`, `Answer Relevancy=0.8714`, `2/14` false abstentions).
- [`2026-12-18-kv-v2-dot-leaders-stress`](../2026-12-18-kv-v2-dot-leaders-stress/conclusions.md) evaluated **`KV v2`** (`<br>` sanitization, merged 2-row headers, active `Sub-section:` propagation) on a different **10-question stress suite** (`9` answerable + `1` abstention probe).

This experiment re-runs **`KV v2` + `$0` FlashRank ONNX** against the clean **Baseline** on the exact original **16-question suite** from `2026-12-18-dot-leaders-tables` for a clean apples-to-apples comparison across `Baseline`, `KV v1`, `KV v1 + llm_listwise`, and `KV v2`.

## 2. Indexes & Control

Both indexes already exist in Postgres (same document SHA-256 `85892784e40097d17ece39acc7b90834141530c9a669b4941c96eca9af325ca6`):
- **Side A (`baseline`, control):** `recursive (512/64)`, `normalize_dot_leaders=false`, `table_format="markdown"` (`d8adb616-6fb9-48e2-800f-545c2c08c2c1`).
- **Side B (`recursive_norm_kv_v2`, treatment):** `recursive (512/64)`, `normalize_dot_leaders=true`, `table_format="key_value"` (`cc97f96c-1eb5-4f8b-9f10-ddf2ae5beaea`, 330 chunks built with KV v2).

## 3. Hypothesis & Falsifiable Success Criteria

Running `KV v2` + `$0` local ONNX FlashRank on the original 16-question suite eliminates the `Table A-5` 2025/2026 swap bug and narrows the gap to `KV v1 + llm_listwise` without paid LLM reranking latency or cost:

1. **Table A-5 Header Fix (`q3`):** Zero 2025/2026 column swap on `q3` (`3.2% / 3.3% / 2.7%` for Nov. 2026 vs `3.4% / 3.5% / 2.5%` for Nov. 2025), with `faithfulness=1.0` and `answer_relevancy >= 0.9`.
2. **Retrieval Gain Over `KV v1` (`b3-dot-norm-kv`):** `Hit@5 > 0.7857` and `Recall@5 > 0.7268` across `q1`–`q14`.
3. **Abstention Safety (`q15`–`q16`):** `100%` abstention pass rate (`2/2`) on both sides.
4. **No Prose Regression (`q13`–`q14`):** Maintain `Recall@5 = 1.000` and clean answers on FAQ/Technical Note negative controls.

## 4. Planned Batch & Budget Expectation

- **Batch (`b1-baseline-vs-kv-v2`):** `16` Arena side-pairs (`strategy_comparison`, `q1`–`q16`), `openai/gpt-4.1-mini` generator and judge.
- **Expected Actual Spend:** `~$0.04` (matching previous identical 16-query FlashRank batches: `$0.0401–$0.0412`).
