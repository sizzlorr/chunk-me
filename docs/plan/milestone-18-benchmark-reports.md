← [Master Plan](../PLAN.md) · [Prev: M17](milestone-17-permission-aware-rag.md) · [Next: M19](milestone-19-cli-rag-bench.md)

# Milestone 18: Persisted Benchmark Reports, `/api/v1/results` API & `/results/{id}` Analytics UI

### Goal & Scope
Persist self-contained RAG benchmark reports (runs, retrieval snapshots, near-miss chunks, stage latency & cost telemetry, LLM-as-a-Judge scores, deterministic failure taxonomy, and Markdown conclusions) in PostgreSQL, expose `/api/v1/results` CRUD with readable slug or UUID lookup and role-based publishing permissions, upgrade `/results` to include a saved-reports directory alongside the existing public showcase, add `/results/{id}` dynamic report rendering (Conclusions, Failure Taxonomy, Stage Latency Breakdown, Quality-vs-Cost Pareto, and expandable chunk/near-miss drill-down), and wire an optional **Save / Publish Report** action inside `BatchRunnerPanel`.

### Dependencies
- Zero new backend or frontend dependencies (1 Alembic table migration adding `benchmark_reports`).

### File Tree
```text
chunk_me/
├── alembic/versions/
│   └── 0004_benchmark_reports.py                 # benchmark_reports table (UUID PK, unique slug, JSONB snapshot + conclusions)
├── src/chunk_me/
│   ├── db/models.py                              # BenchmarkReport SQLAlchemy 2.0 mapped model
│   ├── schemas/
│   │   └── results.py                            # BenchmarkReportCreate, Update, Summary, Detail, Payload & FailureTaxonomySummary
│   ├── services/
│   │   └── results.py                            # Snapshot builder from arena_run_ids or payload, failure aggregator, slug & visibility guards
│   ├── api/v1/
│   │   ├── results.py                            # POST/GET/PATCH/DELETE /api/v1/results endpoints
│   │   └── router.py                             # Mount results.router under /api/v1
│   └── main.py                                   # Route-aware SEO meta & SPA fallback for /results/{id_or_slug}
├── frontend/src/
│   ├── api/
│   │   ├── types.ts                              # Strict TypeScript mirrors for BenchmarkReport* & FailureTaxonomy schemas
│   │   └── client.ts                             # listResults, getResult, createResult, updateResult, deleteResult (optional Bearer token on reads)
│   ├── App.tsx                                   # Match /results and /results/:id without LoginGate while passing optional auth
│   └── components/
│       ├── results/
│       │   ├── parseResultsJson.ts               # Detect native BenchmarkReportPayload (schema_version: 1) vs legacy Langfuse JSON
│       │   ├── ResultsCharts.tsx                 # Existing 4 charts + StageLatencyChart, QualityCostParetoChart & FailureTaxonomyChart
│       │   └── ResultsReportPage.tsx             # /results directory + /results/:id Conclusions, charts, chunk/near-miss drill-down & owner edit/delete
│       └── center-pane/
│           ├── BatchRunnerPanel.tsx              # Optional "Save / Publish Report" trigger for completed batch runs
│           └── CenterArenaPane.tsx               # Wire Save/Publish modal/action to POST /api/v1/results
└── tests/
    ├── unit/
    │   └── test_results_api.py                   # Slug validation, admin vs demo permissions, 404 isolation, snapshot & failure-taxonomy rollup
    └── integration/
        └── test_results_db.py                    # Postgres persistence, slug/UUID lookup, TTL independence & visibility filtering
```

### Core Components & Contracts

1. **`benchmark_reports` Schema & TTL Immunity (`alembic/versions/0004_benchmark_reports.py`, `db/models.py`)**:
   - Create `benchmark_reports` with:
     - `id`: `UUID` PK (`default=uuid4`)
     - `slug`: `String(80)`, nullable, unique index
     - `session_id`: `String(128)`, nullable, indexed
     - `is_public`: `Boolean`, `default=False`, indexed
     - `title`: `String(200)`, non-null
     - `document_filename`: `String(255)`, non-null
     - `experiment_meta`: `JSONB` (shared & batch configs, document structural features, git SHA, judge model, total USD cost, summary metrics)
     - `payload_json`: `JSONB` (self-contained snapshot of runs including `retrieval_a`/`retrieval_b`, `chunks`, `near_miss_chunks`, `metrics_a`/`metrics_b`, `eval_result`, `config_a`/`config_b`, `langfuse_trace_url`, plus optional `expect_abstention` / `expected_pages` / `expected_facts`)
     - `conclusions_md`: `Text`, `default=""`
     - `created_at` & `updated_at`: timezone-aware timestamps
   - Intentionally store **no** `ON DELETE CASCADE` foreign keys to `documents` or `arena_runs` so `SessionCleanupWorker` expiring temporary uploads never orphans or deletes saved benchmark reports.

2. **ID/Slug Resolution & Role-Based Permissions (`schemas/results.py`, `services/results.py`, `api/v1/results.py`)**:
   - Strict slug validation via regex `^[a-z0-9][a-z0-9-]{2,79}$` (rejecting reserved path segments such as `new` and `data`). When `slug` is omitted on create, auto-generate a unique slug from `title`.
   - Lookup (`{id_or_slug}`) parses UUID first; otherwise queries `BenchmarkReport.slug`.
   - **Read (`GET /api/v1/results`, `GET /api/v1/results/{id_or_slug}`):** Accept optional Bearer JWT (`get_optional_session`). Unauthenticated callers see `is_public=True` only; authenticated callers see `is_public=True OR session_id == current_session.session_id`. Non-owner reads of private reports return `HTTP 404` to avoid existence leakage.
   - **Create (`POST /api/v1/results`):** Requires authenticated session. Only `session.role == "admin"` may set `is_public=True`; a `demo` session requesting `is_public=True` receives `HTTP 403 Forbidden`. Accepts either `arena_run_ids: list[UUID]` (server loads session-accessible `ArenaRun` rows and builds the self-contained snapshot) OR a validated `payload` object (bounded to `<= 10 MB`).
   - **Update / Delete (`PATCH /api/v1/results/{id_or_slug}`, `DELETE /api/v1/results/{id_or_slug}`):** Allowed only when `session.role == "admin"` or `report.session_id == session.session_id`; only `admin` may flip `is_public` to `True`.

3. **Native Payload Normalization & Backward Compatibility (`parseResultsJson.ts`)**:
   - Define `BenchmarkReportPayload` (`schema_version: 1`) carrying full `ArenaRunRead`-grade entries (`retrieval_a`/`retrieval_b` with `chunks`, `near_miss_chunks`, `RetrievalTelemetry`, `metrics_a`/`metrics_b`, `eval_result`, `config_a`/`config_b`, `langfuse_trace_url`) plus optional query tags (`category`, `expect_abstention`, `expected_pages`, `expected_facts`).
   - `parseResultsJson.ts` detects native `schema_version: 1` payloads while keeping full compatibility with legacy Langfuse export arrays so `/results` default `/data/results.json` and manual JSON drag-and-drop continue working without regressions.
   - Separate **Answerable Quality** vs **Abstention Accuracy** cleanly using `expect_abstention` or `eval_result.rubric === "abstention"`, preventing abstention probes from skewing answerable relevancy averages.

4. **Charts, Conclusions & Per-Query Drill-Down (`ResultsCharts.tsx`, `ResultsReportPage.tsx`)**:
   - Keep the existing 4 charts (`SuiteQualityChart`, `SuiteVerdictChart`, `SuiteLatencyChart`, `QuerySuiteHeatmap`) and add 3 new charts:
     - `StageLatencyChart`: stacked `embed_ms` + `db_search_ms` + `rerank_ms` + `generation_ttft` + `generation_tail` per suite/side.
     - `QualityCostParetoChart`: composite answerable score vs total USD cost (`metrics.cost_usd + telemetry.rerank_cost_usd`).
     - `FailureTaxonomyChart`: counts across the 5 deterministic failure-mode buckets (*Reranker Demotion*, *Cutoff Miss*, *Retrieval / Chunking Miss*, *Synthesis / Citation Error*, *Abstention Error*).
   - On `/results`, display the public showcase alongside a Saved Reports directory linking to `/results/{slug}` (or `/results/{id}`).
   - On `/results/{id}`, render `conclusions_md` via `safeMarkdown.tsx`, Failure Taxonomy summary, all charts, and an expandable per-query drill-down showing Side A & Side B retrieved `chunks` + `near_miss_chunks` (`raw_rank → final_rank`, dense/sparse/RRF/rerank scores, page numbers), judge `notes`, and clickable `langfuse_trace_url`. Include inline Edit Conclusions / Delete controls for report owners and admins.

5. **SPA Routing, SEO & Batch Runner Publish (`main.py`, `App.tsx`, `BatchRunnerPanel.tsx`)**:
   - Update `App.tsx` to match `/results` and `/results/:id`, loading the public or session-accessible report without requiring `LoginGate` while forwarding the active Bearer token when signed in.
   - Update `_render_seo_meta_block` and `_mount_static_spa` in `main.py` so `/results/{id_or_slug}` serves `index.html` with route-accurate canonical tags (and only injects `/data/results.json` preload on `/results`). Preserve `ALLOW_IFRAME_EMBEDDING` and `/api/` 404 isolation.
   - Add an optional **Save / Publish Report** button in `BatchRunnerPanel.tsx` / `CenterArenaPane.tsx` wired to `POST /api/v1/results` using completed batch `arena_run_ids` (defaulting `is_public=false` for `demo`, toggleable `is_public` for `admin`).

### Verification Steps & Definition of Done
1. `uv run alembic upgrade head` applies `0004_benchmark_reports` cleanly.
2. `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy .`, `uv run pytest -v` -> all pass (covering slug validation, admin vs demo permissions, 404 private isolation, snapshot creation from `arena_run_ids` and bounded payload, TTL cleanup independence, and failure-taxonomy rollups).
3. `cd frontend && npm run build` -> passes cleanly with 0 TypeScript or Vite errors.
4. Append Milestone 18 entry to `docs/DEV_LOG.md` and mark Milestone 18 `Done` in `docs/PLAN.md`.
