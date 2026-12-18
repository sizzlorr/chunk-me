# Experiment Goal: <Experiment Title>

- **Date:** `<YYYY-MM-DD>`
- **Slug:** `<slug>` (must match `shared.slug` in `configs.json`)
- **Document:** `./document.pdf` (or `document_id: <uuid>`)

## 1. Hypothesis
State the concrete hypothesis being tested and what measurable change is expected.

- *Example:* Parent-Child chunking (`1200/256`) will improve `multi_chunk_synthesis` faithfulness and `Recall@5` compared to the clean Recursive (`512/64`) baseline without degrading `abstention_probe` pass rate.

## 2. Baseline-First Control & Isolated Variables
- **Clean Baseline (`baseline`):** `recursive` (`chunk_size=512`, `chunk_overlap=64`), default clean preprocessing (`contextual_prefix=false`, `strip_headers_footers=false`, `normalize_dot_leaders=false`, `table_format="markdown"`), `hybrid_rrf` (`top_k=5`, `rrf_k=60`).
- **Treatment Variable(s):**
  - `b1-strategy`: Swaps chunking strategy (`baseline` vs `parent_child`), keeping model and retrieval defaults fixed.
  - `b2-rerank-ablation`: Toggles FlashRank reranking (`use_reranker=false` vs `true`) on the fixed `baseline` index.

## 3. Falsifiable Success Criteria
- Answerable win rate or composite score improves by `>= X%` on treatment vs baseline.
- `abstention_probe` pass rate remains `100%` (no new hallucinations).
- Added p95 latency stays within `<budget> ms` and added cost stays within `<budget> USD/query`.

## 4. Budget & Execution Plan
- Run `validate` and `dry-run` before spending API credits.
- Execute with explicit `--max-usd` cap (e.g. `--max-usd 1.00`).
