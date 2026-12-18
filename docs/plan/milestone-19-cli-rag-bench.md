← [Master Plan](../PLAN.md) · [Prev: M18](milestone-18-benchmark-reports.md)

# Milestone 19: CLI RAG Benchmark Runner & `rag-design` / `rag-run` Experiment Skills

### Goal & Scope
Build a deterministic HTTP/SSE RAG benchmark CLI (`scripts/rag_bench.py` backed by typed modules under `src/chunk_me/bench/`) and two paired project skills (`.agents/skills/rag-design/SKILL.md` and `.agents/skills/rag-run/SKILL.md`) that turn ad-hoc RAG experiments into a reproducible, git-tracked, Baseline-First scientific workflow publishing self-contained reports directly to `/results/{slug}`.

### Dependencies
- Zero new Python runtime or dev dependencies (`httpx`, `pydantic`, and `pydantic-settings` are already declared in `pyproject.toml`).
- Requires Milestone 18's `POST /api/v1/results` and `/results/{id_or_slug}` endpoints for publishing.

### File Tree
```text
chunk_me/
├── .gitignore                                    # Ignore experiments/**/*.pdf, experiments/**/runs/, experiments/**/.state.json
├── .agents/skills/
│   ├── rag-design/
│   │   └── SKILL.md                              # Hypothesis agreement, optional --retrieval-only checks, scaffold experiments/<date>-<slug>/ + dry-run
│   └── rag-run/
│       └── SKILL.md                              # Execute approved experiment, analyze failure slices, write conclusions.md, publish /results/{slug}
├── src/chunk_me/bench/
│   ├── __init__.py
│   ├── schemas.py                                # ExperimentConfig (shared + named indexes + batches), QuestionSet, RunState & FailureClassification
│   ├── analysis.py                               # Answerable vs Abstention rollup, Recall@K, stage latency percentiles, cost & 5-bucket failure classifier
│   └── client.py                                 # Async httpx HTTP/SSE runner (auth, upload, index poll, retrieve, arena SSE, 429 backoff, --max-usd guard)
├── scripts/
│   └── rag_bench.py                              # CLI: validate | dry-run | suggest-questions | retrieve | run | analyze | publish
└── tests/unit/
    ├── test_bench_schemas.py                     # Shared/batch config merging, Baseline-First checks & ArenaStreamRequest validation
    ├── test_bench_analysis.py                    # Answerable/Abstention split, Recall@K, 5-bucket failure classifier & stage latency/cost rollups
    └── test_bench_client.py                      # MockTransport tests: auth, 429 Retry-After, SSE parsing, --max-usd circuit breaker, resume & publish
```

### Core Components & Contracts

1. **Git-Tracked Experiment Folder Layout (`experiments/<YYYY-MM-DD>-<slug>/`, `.gitignore`)**:
   - **Committed in git:** `goal.md` (hypothesis, Baseline-First invariant, success criteria, document metadata), `questions.json`, `configs.json`, and `conclusions.md`.
   - **Gitignored:** `experiments/**/*.pdf`, `experiments/**/runs/` (raw `ArenaRunRead` snapshots + `analysis_summary.json`), and `experiments/**/.state.json` (resumable per-batch/per-query checkpoint state).

2. **Shared + Per-Batch `configs.json` Schema (`src/chunk_me/bench/schemas.py`)**:
   - `shared`: `slug`, `title`, `document` (`path` or `document_id`), `indexes` (named map of `ChunkingConfig` definitions created or reused once by `config_hash`), `model`, `judge_model`, `run_eval` (default `true`), and `pipeline_defaults` (`SidePipelineConfig` base fields).
   - `batches`: ordered list of named A/B comparisons (`id`, `label`, `mode`, `side_a: { index?, model?, pipeline_overrides? }`, `side_b: { index?, model?, pipeline_overrides? }`, optional `question_ids`).
   - Each batch deep-merges `side_a` / `side_b` onto `shared` and validates strictly against `ArenaStreamRequest` invariants (`model_comparison`, `strategy_comparison`, `ablation`). Enforce explicit baseline labeling aligned with `AGENTS.md`'s **Baseline-First** rule.

3. **Hybrid `questions.json` Schema (`src/chunk_me/bench/schemas.py`)**:
   - Ordered list of `{ id, question, category, expect_abstention, rationale, source ("suggested" | "targeted"), expected_pages?: int[], expected_facts?: string[] }`.
   - Every Arena request forwards `expect_abstention` to `POST /api/v1/arena/stream`, ensuring abstention probes are graded under `rubric="abstention"` instead of artificially depressing standard-rubric `answer_relevancy`.

4. **Deterministic HTTP/SSE Runner & Cost Guard (`src/chunk_me/bench/client.py`, `scripts/rag_bench.py`)**:
   - CLI subcommands:
     - `validate`: offline Pydantic validation of `configs.json` and `questions.json`.
     - `dry-run`: computes index jobs, total Arena queries, and estimated USD cost/wall-clock range without spending API credits.
     - `suggest-questions`: authenticates, ensures document is uploaded, calls `POST /api/v1/documents/{id}/suggest-questions`, and merges seeded questions into `questions.json`.
     - `retrieve`: low-cost `--retrieval-only` probe calling `POST /api/v1/documents/{id}/retrieve` for Phase 1 hypothesis checks.
     - `run`: executes approved batches over `POST /api/v1/arena/stream` SSE, fetches full `ArenaRunRead` records (including `retrieval_a`/`retrieval_b`, `chunks`, `near_miss_chunks`, `RetrievalTelemetry`, `eval_result`, and `langfuse_trace_url`), checkpoints after every query, respects `Retry-After` on `429`, retries transient `5xx`, and halts cleanly before exceeding `--max-usd`.
     - `analyze`: builds distilled `analysis_summary.json` for agent review without flooding context with full raw run dumps.
     - `publish`: validates `conclusions.md` + snapshot and publishes via `POST /api/v1/results` (returning `/results/{slug}`).
   - Reads credentials from `--passcode` or `.env` (`ADMIN_ACCESS_PASSCODE` / `DEMO_ACCESS_PASSCODE`) and never prints tokens or secrets.

5. **Deterministic Analysis & 5-Bucket Failure Classifier (`src/chunk_me/bench/analysis.py`)**:
   - Computes Answerable vs. Abstention split metrics, optional deterministic `Recall@K` / `Hit@K` (when `expected_pages` or `expected_facts` are provided), p50/p95 stage latencies (`embed_ms`, `db_search_ms`, `rerank_ms`, `ttft_ms`, `total_ms`), and total USD spend (`metrics.cost_usd + telemetry.rerank_cost_usd`).
   - Classifies every low-scoring or losing query side into 5 mutually prioritized root-cause buckets:
     1. `reranker_demotion` — relevant chunk ranked high in `raw_rank` but fell below cutoff into `near_miss_chunks`.
     2. `cutoff_miss` — relevant chunk landed in `near_miss_chunks` (`top_k + 1`..`top_k + 5`).
     3. `retrieval_or_chunking_miss` — relevant evidence absent from both `chunks` and `near_miss_chunks`.
     4. `synthesis_or_citation_error` — relevant evidence delivered in `chunks`, yet low `faithfulness` or non-empty `invalid_indices`.
     5. `abstention_error` — incorrect `abstained` behavior relative to `expect_abstention`.

6. **Two-Skill Human-in-the-Loop Workflow (`.agents/skills/rag-design/SKILL.md`, `.agents/skills/rag-run/SKILL.md`)**:
   - **`rag-design`:** Align on hypothesis & baseline -> optionally run cheap `--retrieval-only` probes -> request approval -> scaffold `experiments/<YYYY-MM-DD>-<slug>/` (`goal.md`, hybrid `questions.json`, `configs.json`) -> run `validate` + `dry-run` cost/time estimate -> stop for user review and edits.
   - **`rag-run`:** Confirm approved folder & `--max-usd` cap -> run `scripts/rag_bench.py run` -> run `analyze` -> inspect `analysis_summary.json` and top failure slices (exact chunk ranks, page numbers, near-misses, judge notes) -> author grounded `conclusions.md` -> run `publish` -> return `/results/{slug}`.

### Verification Steps & Definition of Done
1. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest -v` -> all pass (covering schema inheritance/validation, all 5 failure classifications, Recall@K math, `httpx.MockTransport` HTTP/SSE parsing, `429 Retry-After` pacing, `--max-usd` circuit breaker, resume checkpoints, and `/api/v1/results` publishing).
2. `uv run python scripts/rag_bench.py --help` plus `validate` and `dry-run` against a sample experiment fixture succeed cleanly offline.
3. Append Milestone 19 entry to `docs/DEV_LOG.md` and mark Milestone 19 `Done` in `docs/PLAN.md`.
