# Experiment Goal: KV Table Reranker Ablation — FlashRank ONNX vs Raw RRF vs LLM Listwise

- **Date:** `2026-12-18`
- **Slug:** `kv-reranker-ablation`
- **Document:** `../../data-tests/tests-src/US-THE-EMPLOYMENT-SITUATION-NOV-2026.pdf` (reusing the cached `recursive_norm_kv` index from `dot-leaders-tables` via identical `config_hash`)
- **Generator & Judge Model:** `openai/gpt-4.1-mini` (via OpenRouter)
- **Embedding Provider:** `openrouter` (`openai/text-embedding-3-small`, 768 dims)

## 1. Hypotheses

In Round 1 (`dot-leaders-tables`), `recursive_norm_kv` (`normalize_dot_leaders=true`, `table_format="key_value"`) with FlashRank ONNX (`H3`) doubled `Recall@5` (`0.3321 -> 0.7268`), yet still missed deep-table and cross-table rows on `q6`, `q7`, `q10`, and `q12`. This follow-up tests whether ONNX FlashRank (`ms-marco-MiniLM-L-12-v2`, 512 WordPiece cap) still interferes with KV-compressed tables:

### H4a — FlashRank ONNX vs Raw Hybrid RRF on KV Chunks (`b1-kv-no-rerank`)
Disabling ONNX FlashRank (`use_reranker=false`) on `recursive_norm_kv` isolates whether FlashRank still demotes dense KV-serialized rows (specifically `q6`, `q7`, `q10`, `q12`) or whether KV compression eliminated FlashRank interference (in which case FlashRank ONNX should match or outperform raw hybrid RRF).

### H4b — FlashRank ONNX vs Table-Aware LLM Listwise Reranker on KV Chunks (`b2-kv-llm-listwise`)
Replacing ONNX FlashRank with `reranker_model="llm_listwise"` (`openai/gpt-4.1-mini`, `1,500`-token candidate window, explicit table-aware ranking prompt) improves `Recall@5`, `faithfulness`, and `answer_relevancy` on deep-table and multi-table queries (`q6`, `q7`, `q10`, `q11`, `q12`) relative to `H3 Baseline (KV + FlashRank ONNX)`, while quantifying the added rerank latency and USD cost per query.

## 2. Higher-Tier Baseline Control & Isolated Variables

- **Intentional Higher-Tier Baseline Control (`recursive_norm_kv`):** `recursive` (`chunk_size=512`, `chunk_overlap=64`), `normalize_dot_leaders=true`, `table_format="key_value"`, `embedding_provider="openrouter"`.
  - *Note on `baseline_warnings`:* `scripts/rag_bench.py validate` emits an advisory warning because `recursive_norm_kv` enables `normalize_dot_leaders=True` and `table_format='key_value'`. This is intentional: Round 1 already established clean Markdown baseline vs `H3`, and this ablation isolates **only the reranking stage** on top of the winning `H3` index.
- **Batches (`ablation` mode on shared `recursive_norm_kv` index):**
  - `b1-kv-no-rerank`: `H3 Baseline (KV + FlashRank ONNX)` vs `KV + No Reranker (Raw Hybrid RRF)` (`use_reranker=false`).
  - `b2-kv-llm-listwise`: `H3 Baseline (KV + FlashRank ONNX)` vs `KV + LLM Listwise (GPT-4.1 Mini)` (`reranker_model="llm_listwise"`, `llm_reranker_model="openai/gpt-4.1-mini"`).

## 3. Falsifiable Success Criteria

- **Retrieval & Win Rate:** Determine whether `No Reranker` or `LLM Listwise` improves `Recall@5` (`>= +0.05`) and reduces `false_abstentions` (`4` in H3) or `wins_b > wins_a` without regressing on clean-prose controls (`q13`–`q14`).
- **Abstention Safety:** `abstention_probe` pass rate (`q15`–`q16`) remains `100%` across every side.
- **Cost & Latency Trade-off Quantified:** Measure exact added `rerank_ms` and `rerank_cost_usd` for `llm_listwise` vs `0.00` USD / `~1.6s` for ONNX FlashRank vs `0.0s` for raw RRF.

## 4. Budget & Execution Plan

1. Run offline `validate` and `dry-run` (`$0` spend).
2. Run a zero-LLM-cost retrieval-only probe on `q6`, `q7`, `q10`, and `q12` comparing `FlashRank ONNX` vs `No Reranker` on the cached `recursive_norm_kv` index (`$0` spend; do **not** run `llm_listwise` until user approves spend).
3. Halt for explicit user approval and `--max-usd` cap before invoking `rag-run`.
