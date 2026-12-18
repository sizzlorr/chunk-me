# Implementation Plan: CLI RAG Benchmark Runner & `rag-design` / `rag-run` Experiment Skills

- **Spec:** [spec.md](./spec.md)
- **Branch:** `feat/m19-cli-rag-bench`

## 1. Architecture & Layer Mapping
| Layer | Target Files | Responsibility |
| :--- | :--- | :--- |
| Repo config | `.gitignore` | Ignore `experiments/**/*.pdf`, `experiments/**/runs/`, `experiments/**/.state.json` |
| `bench/` schemas | `src/chunk_me/bench/__init__.py`, `src/chunk_me/bench/schemas.py` | Experiment config inheritance, Baseline-First & `ArenaStreamRequest` validation, `QuestionSet`, `RunState`, `AnalysisSummary`, `DryRunEstimate` |
| `bench/` analysis | `src/chunk_me/bench/analysis.py` | Answerable/Abstention split, `Recall@K`/`Hit@K`, p50/p95 stage latencies, USD spend, M18 5-bucket taxonomy & compact failure slices |
| `bench/` client | `src/chunk_me/bench/client.py` | Async `httpx` HTTP/SSE runner, `pydantic-settings` credentials, `429 Retry-After` & `5xx` retries, `--max-usd` guard, checkpoints, `/api/v1/results` publish |
| CLI script | `scripts/rag_bench.py` | Typed `argparse` CLI: `validate`, `dry-run`, `suggest-questions`, `retrieve`, `run`, `analyze`, `publish` |
| Project skills | `.agents/skills/rag-design/SKILL.md`, `.agents/skills/rag-run/SKILL.md` | Paired HITL experiment design and execution/analysis/publishing skills |
| Unit tests | `tests/unit/test_bench_schemas.py`, `tests/unit/test_bench_analysis.py`, `tests/unit/test_bench_client.py` | Offline unit and `httpx.MockTransport` integration coverage |

## 2. Ordered Implementation Checklist
- [x] **1.** Update `.gitignore` to ignore `experiments/**/*.pdf`, `experiments/**/runs/`, and `experiments/**/.state.json` (`.gitignore`).
- [x] **2.** Create `src/chunk_me/bench/__init__.py` and `src/chunk_me/bench/schemas.py` with `ExperimentConfig`, `QuestionSet`, `RunState`, `DryRunEstimate`, and `AnalysisSummary` models enforcing Baseline-First and `ArenaStreamRequest` validation (`src/chunk_me/bench/__init__.py`, `src/chunk_me/bench/schemas.py`).
- [x] **3.** Create `src/chunk_me/bench/analysis.py` with deterministic Answerable/Abstention rollups, `Recall@K`/`Hit@K`, p50/p95 stage latencies, USD spend accounting, M18 5-bucket classification, `build_report_payload`, and compact `top_failure_slices` (`src/chunk_me/bench/analysis.py`).
- [x] **4.** Create `src/chunk_me/bench/client.py` with `BenchEnvSettings`, `estimate_dry_run`, and `RagBenchClient` (auth, document upload/reuse, index reuse/poll, `suggest-questions`, `retrieve`, SSE `arena/stream`, `429 Retry-After` + `5xx` retry, `--max-usd` guard, `.state.json` resume, and `publish`) (`src/chunk_me/bench/client.py`).
- [x] **5.** Create `scripts/rag_bench.py` implementing `validate`, `dry-run`, `suggest-questions`, `retrieve`, `run`, `analyze`, and `publish` (`scripts/rag_bench.py`).
- [x] **6.** Create `.agents/skills/rag-design/SKILL.md` and `.agents/skills/rag-run/SKILL.md` (`.agents/skills/rag-design/SKILL.md`, `.agents/skills/rag-run/SKILL.md`).
- [x] **7.** Write unit tests in `tests/unit/test_bench_schemas.py`, `tests/unit/test_bench_analysis.py`, and `tests/unit/test_bench_client.py` (`tests/unit/test_bench_schemas.py`, `tests/unit/test_bench_analysis.py`, `tests/unit/test_bench_client.py`).
- [x] **8.** Run all quality gates (`ruff check`, `ruff format --check`, `mypy --strict`, `pytest`, CLI offline smoke check, `frontend npm run build`).

## 3. Verification Commands
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run mypy .`
- `uv run pytest -v`
- `uv run python scripts/rag_bench.py --help`
- `uv run python scripts/rag_bench.py validate <fixture>` & `dry-run <fixture>`
- `cd frontend && npm run build`

## 4. Risks & Gotchas
- Support both `ADMIN_PASSCODE`/`DEMO_PASSCODE` and `ADMIN_ACCESS_PASSCODE`/`DEMO_ACCESS_PASSCODE` in `BenchEnvSettings` without using `os.environ`.
- `ArenaRunRead` has no single-run `GET /api/v1/arena/runs/{run_id}` route; fetch via `GET /api/v1/arena/runs?document_id=...` with SSE-assembled fallback.
- Ensure `scripts/rag_bench.py` is fully `mypy --strict` compliant.
- Do not modify `docs/DEV_LOG.md` or `docs/PLAN.md` during `start-issue`.
