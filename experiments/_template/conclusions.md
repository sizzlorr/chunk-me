# Conclusions: <Experiment Title>

> Populate this file after running `scripts/rag_bench.py analyze <experiment_dir>` and inspecting `runs/analysis_summary.json` before calling `publish`.

## 1. Executive Summary
- **Outcome:** `<Confirmed / Rejected / Inconclusive>`
- **Total Runs:** `0` | **Total Spend:** `$0.0000`
- **Headline Finding:** Summarize the primary winner, effect size, and trade-offs observed across batches.

## 2. Metric Comparison (Answerable vs Abstention, Latency & Cost)

| Batch | Side A (Baseline) | Side B (Treatment) | Wins (A / B / Tie) | Abstention Pass (A / B) | Recall@K (A / B) | p95 Total ms (A / B) | Total Cost USD |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `b1-strategy` | Recursive 512/64 | Parent-Child 1200/256 | — | — | — | — | — |
| `b2-rerank-ablation` | No Reranker | FlashRank Reranker | — | — | — | — | — |

## 3. Failure Taxonomy & Top Failure Slices
- Summarize counts across the 5 buckets (`reranker_demotion`, `cutoff_miss`, `retrieval_or_chunking_miss`, `synthesis_or_citation_error`, `abstention_error`).
- Cite specific `question_id`, `raw_rank` vs `final_rank`, `page_number`, and near-miss evidence from `runs/analysis_summary.json`.

## 4. Decision & Next Iteration
- **Adopt / Reject:** Which configuration should become the default or next baseline, and why.
- **Follow-Up Hypothesis:** Next concrete variable to isolate.
