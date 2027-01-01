---
name: rag-run
description: >-
  Invoke only when explicitly requested by the user. Executes an approved
  ChunkMe RAG benchmark experiment under experiments/<YYYY-MM-DD>-<slug>/ with a
  --max-usd budget cap, runs offline 5-bucket failure analysis, inspects top
  failure slices, authors grounded conclusions.md, and publishes the report to
  /results/{slug}.
---

# RAG Experiment Runner & Analyst (`chunk_me`)

Executes an approved `rag-design` experiment folder deterministically over HTTP/SSE, distills failures into compact evidence slices, writes grounded conclusions, and publishes a self-contained report to `/results/{slug}`.

---

## Workflow Rules

- **Confirm Approval & Budget Cap First:** Before invoking `run`, verify `experiments/<date>-<slug>/` (`goal.md`, `configs.json`, `questions.json`) is approved and confirm the `--max-usd` cap with the user (or use the explicitly approved cap).
- **Never Print Secrets:** Passcodes and Bearer JWTs stay in `.env` / `--passcode` and are never echoed to terminal logs or `conclusions.md`.
- **Evidence-Grounded Conclusions Only:** Every claim in `conclusions.md` must cite exact observed metrics, run IDs, chunk `raw_rank`/`final_rank`, `page_number`s, `near_miss_chunks`, or `judge_notes` from `runs/analysis_summary.json`. Never fabricate numbers.

---

## Step 1 — Preflight Validate & Dry-Run

Verify the approved folder and inspect the cost/query plan before spending credits:
```bash
uv run python scripts/rag_bench.py validate experiments/<date>-<slug>
uv run python scripts/rag_bench.py dry-run experiments/<date>-<slug>
```

---

## Step 2 — Execute Arena Batches with `--max-usd`

Run the benchmark (resumable via `.state.json`; re-run the same command to resume after a pause or rate-limit):
```bash
uv run python scripts/rag_bench.py run experiments/<date>-<slug> \
  --max-usd <approved_cap> \
  --delay 1.0
```
- Optional flags: `--base-url http://localhost:8000`, `--batch <id>` (repeatable), `--no-resume`.
- If `halted_by_budget=True`, report cumulative spend and completed query count to the user before proceeding or raising `--max-usd`.

---

## Step 3 — Run Deterministic Analysis & Inspect Failure Slices

Distill raw `runs/<batch_id>/<question_id>.json` snapshots into `runs/analysis_summary.json` without flooding context:
```bash
uv run python scripts/rag_bench.py analyze experiments/<date>-<slug>
```

Read `runs/analysis_summary.json` and examine:
1. **Answerable vs. Abstention Split:** Compare `wins_a`/`wins_b`/`ties`, mean `faithfulness`, `answer_relevancy`, `citation_accuracy`, `invalid_citations`, `false_abstentions`, `Hit@K`, `Recall@K`, and Abstention `pass_rate_a`/`pass_rate_b`.
2. **Stage Latency & Spend:** Compare p50/p95 `embed_ms`, `db_search_ms`, `rerank_ms`, `ttft_ms`, `total_ms`, and `total_cost_usd`.
3. **5-Bucket Failure Taxonomy (`failure_taxonomy`) & `top_failure_slices`:**
   - `reranker_demotion`: relevant evidence ranked high in `raw_rank` but demoted into `near_miss_chunks`.
   - `cutoff_miss`: relevant evidence landed just outside `top_k` in `near_miss_chunks`.
   - `retrieval_or_chunking_miss`: relevant evidence absent from both `delivered_chunks` and `near_miss_chunks`.
   - `synthesis_or_citation_error`: evidence delivered in `delivered_chunks`, yet low faithfulness or invalid `[n]` citations.
   - `abstention_error`: false refusal on an answerable query or hallucinated answer on an `abstention_probe`.

---

## Step 4 — Author Grounded `conclusions.md`

Write `experiments/<date>-<slug>/conclusions.md` containing:
1. **Hypothesis Verdict:** Supported / Refuted / Inconclusive against `goal.md` success criteria.
2. **Answerable & Abstention Results Table:** Baseline vs. Treatment numbers from `analysis_summary.json`.
3. **Latency & Cost Trade-off:** p50/p95 stage breakdown and USD cost per batch.
4. **Root-Cause Failure Breakdown:** Specific failure counts and concrete slice citations (question IDs, page numbers, `raw_rank` -> `final_rank`, judge notes).
5. **Recommended Next Experiment:** Concrete follow-up hypothesis (e.g., adjusting `rerank_pool_size`, `table_format`, `chunk_size`, or `contextual_prefix`).

---

## Step 5 — Publish Report to `/results/{slug}`

Publish the self-contained snapshot + `conclusions.md` via `POST /api/v1/results`:
```bash
uv run python scripts/rag_bench.py publish experiments/<date>-<slug>
```
- Pass `--public` (requires admin passcode) to make the report publicly accessible without login.
- Report the published report ID, slug, `/results/{slug}` URL, and remind the user which files in `experiments/<date>-<slug>/` are ready to commit (`goal.md`, `configs.json`, `questions.json`, `conclusions.md`).
