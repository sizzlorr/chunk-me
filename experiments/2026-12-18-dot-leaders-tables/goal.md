# Experiment Goal: Dot Leaders in PDF Tables — Normalization, Reranker Truncation & KV Compression

- **Date:** `2026-12-18`
- **Slug:** `dot-leaders-tables`
- **Document:** `../../data-tests/tests-src/US-THE-EMPLOYMENT-SITUATION-NOV-2026.pdf` (39 pages, 169,910 raw chars, 32 Markdown pipe tables, 816 dot-leader lines accounting for 25.19% of raw characters and up to 56.5% on Page 5)
- **Generator & Judge Model:** `openai/gpt-4.1-mini` (via OpenRouter)
- **Embedding Provider:** `openrouter` (`openai/text-embedding-3-small`, 768 dims)

## 1. Hypotheses

### H1 — Isolated Dot-Leader Noise & Chunk Packing (`b1-dot-norm`)
Enabling `normalize_dot_leaders=true` on clean `recursive (512/64)` reduces token bloat (`141 -> 125` embeddable chunks; `67,068 -> 60,090` tokens), packs more table rows with their headers per chunk, and reduces dense/lexical dot-noise dilution. This is expected to improve `Recall@5`, `Hit@5`, and judge `faithfulness` on heavy dot-leader table queries (`q1`–`q12`, especially `>40%` dot-leader pages) while preserving `100%` accuracy on clean-prose controls (`q13`–`q14`) and `abstention_probe` (`q15`–`q16`).

### H2 — FlashRank WordPiece Truncation & Prose-Distractor Bias (`b2-dot-norm-no-rerank` vs `b1-dot-norm`)
Dot leaders harm FlashRank cross-encoder reranking (`ms-marco-MiniLM-L-12-v2`, hard `512`-token WordPiece window) disproportionately compared to raw `hybrid_rrf`. Because WordPiece splits repeated `.` characters into individual tokens, raw 512-`cl100k`-token table chunks exceed FlashRank's 512-token cap, truncating lower rows and causing FlashRank to prefer clean narrative prose distractors (Pages 1–3) over exact data tables (`q5`, `q8`–`q10`). Comparing `use_reranker=false` (`b2-dot-norm-no-rerank`) against `use_reranker=true` (`b1-dot-norm`) separates embedding/chunk-packing gains from cross-encoder truncation relief.

### H3 — Lost Table Headers & Multi-Page Continuation Splitting (`b3-dot-norm-kv`)
Stripping dot leaders alone still allows `recursive (512/64)` to split long 45–60 row or multi-page tables (e.g., Table B-1 spanning Pages 28–30) mid-body, detaching bottom rows from their month/column headers. Combining `normalize_dot_leaders=true` with `table_format="key_value"` (stitching page-split tables and repeating column names per row) is expected to deliver the strongest `faithfulness` and `answer_relevancy` gains on deep-table tail rows (`q5`–`q7`) and multi-column/multi-row comparisons (`q11`–`q12`), justifying the larger index footprint (`226` chunks / `89,766` tokens).

## 2. Baseline-First Control & Isolated Variables

- **Clean Baseline (`baseline`):** `recursive` (`chunk_size=512`, `chunk_overlap=64`, default separators), `contextual_prefix=false`, `strip_headers_footers=false`, `normalize_dot_leaders=false`, `table_format="markdown"`, `embedding_provider="openrouter"`.
- **Shared Retrieval & Generation Defaults:** `hybrid_rrf` (`top_k=5`, `rrf_k=60`, `dense_weight=1.0`, `sparse_weight=1.0`, `fts_mode="strict_with_or_fallback"`, `use_reranker=true`, `strict_citations=true`, `temperature=0.2`, `max_tokens=2048`), `model="openai/gpt-4.1-mini"`, `judge_model="openai/gpt-4.1-mini"`.
- **Batches:**
  - `b1-dot-norm`: `baseline` vs `recursive_norm` (`normalize_dot_leaders=true`) with FlashRank ON.
  - `b2-dot-norm-no-rerank`: `baseline` vs `recursive_norm` with `use_reranker=false` on both sides.
  - `b3-dot-norm-kv`: `baseline` vs `recursive_norm_kv` (`normalize_dot_leaders=true`, `table_format="key_value"`) with FlashRank ON.

## 3. Falsifiable Success Criteria

- **Retrieval Recall & Ranking (H1/H2/H3):** Treatment improves `Recall@5` and/or `Hit@5` on table strata (`q1`–`q12`) over `baseline` (target `>= +0.10` average `Recall@5` or reduced FlashRank demotion of target table pages).
- **Answer Quality (H1/H3):** Treatment achieves higher answerable win rate / composite score (`>= +5%` composite delta or `wins_b > wins_a`) on table strata, driven by fewer `wrong_chunk_retrieved` and `generator_hallucination` failures.
- **No Regression on Controls:** Clean-prose controls (`q13`–`q14`) show zero score regression, and `abstention_probe` pass rate (`q15`–`q16`) remains `100%` on every side.
- **Token & Latency Trade-off Quantified:** `b1-dot-norm` reduces retrieved `context_tokens` (~10–12%), while `b3-dot-norm-kv` documents exact index-token overhead (`+33.8%` tokens vs `baseline`) against any accuracy gain.

## 4. Budget & Execution Plan

1. Run offline `validate` and `dry-run` (`$0` spend) to confirm zero `baseline_warnings` and bound expected USD spend.
2. Run low-cost retrieval-only probes (`rag_bench.py retrieve`, `$0` LLM generation/judge spend) on `q2`, `q5`, and `q8` across `b1-dot-norm` and `b2-dot-norm-no-rerank` to inspect `raw_rank` vs `final_rank` and `context_tokens` before committing Arena spend.
3. Halt for explicit user review and `--max-usd` cap approval before running `scripts/rag_bench.py run`.
