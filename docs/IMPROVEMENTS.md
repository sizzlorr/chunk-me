# ChunkMe — Post-Milestone Improvements & Technical Debt Roadmap

Synthesized from the **Agent's Critical Reflection & Trade-offs** and **Future Improvements** sections across Milestones 1–7 in [DEV_LOG.md](DEV_LOG.md).

---

## 1. Scoring Criteria

| Dimension | Definition |
| :--- | :--- |
| **Impact** | **High:** Directly prevents data loss, cost overruns, security bypasses, or broken user workflows.<br>**Medium:** Improves UX completeness, observability, analytics accuracy, or developer velocity.<br>**Low:** Nice-to-have optimization beyond current single-container `$0/mo` constraints. |
| **Risk** | **Low:** Isolated change, additive endpoint or UI enhancement, minimal regression surface.<br>**Medium:** Touches auth/rate-limiting/budget hot paths, SSE lifecycle, or requires new test infrastructure.<br>**High:** Architectural shift introducing distributed state, new infrastructure dependencies, or complex concurrency/failure modes. |

---

## 2. Risk × Impact Priority Matrix

| | **Low Risk** | **Medium Risk** | **High Risk** |
| :--- | :--- | :--- | :--- |
| **High Impact** | **Quick Wins — Do First** (`IMP-01` – `IMP-05` **Resolved**) | **Strategic Hardening — Plan Next** (`IMP-06` – `IMP-10`) | **V2 Scale-Out** (`IMP-17`) |
| **Medium Impact** | **Polish & DX** (`IMP-11` – `IMP-14`; `IMP-15` **Resolved**) | **Analytics Upgrade** (`IMP-16`) | **Complex Lifecycle Changes** (`IMP-18`, `IMP-19`) |
| **Low Impact** | — | — | **Defer Until >10 MB Scale** (`IMP-20`) |

---

## 3. Master Improvements Table (Split by Impact & Risk)

### High Impact · Low Risk (Quick Wins — Resolved)

*All 5 Phase 1 Quick Wins (`IMP-01`–`IMP-05`) have been implemented and moved to Section 4 below.*

### High Impact · Medium Risk (Strategic Hardening — Plan Next)

| ID | Milestone(s) | Improvement | Problem / Trade-off (from `DEV_LOG.md`) | Impact | Risk | Target Area |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `IMP-06` | M1 | **Trusted proxy CIDR validation** (`TRUSTED_PROXY_CIDRS`) for `X-Forwarded-For` + scoped Uvicorn `--forwarded-allow-ips` | `_client_ip_from_request` currently trusts the first `X-Forwarded-For` hop unconditionally, allowing IP rate-limit spoofing outside trusted proxies. | High | Medium | [rate_limit.py](../src/chunk_me/core/rate_limit.py), [entrypoint.sh](../scripts/entrypoint.sh) |
| `IMP-07` | M1 | **Degraded-mode in-memory token bucket** for non-LLM routes on Redis blip | Redis outages fail closed with `500` on all rate-limited endpoints; keeping strict Redis limits on Arena/Indexing while degrading gracefully on lightweight routes improves availability. | High | Medium | [rate_limit.py](../src/chunk_me/core/rate_limit.py) |
| `IMP-08` | M7 | **Redis advisory pre-reservation (`INCRBYFLOAT` pre-hold + delta reconcile)** | Spend is currently recorded after stream/batch completion, so concurrent requests near `DAILY_BUDGET_USD_CAP` can slightly overshoot before the `503` gate trips. | High | Medium | [budget.py](../src/chunk_me/core/budget.py), [arena.py](../src/chunk_me/services/arena.py) |
| `IMP-09` | M4 | **Automated frontend test suite** (Vitest for `StrategyForm`/SSE parser + Playwright E2E smoke tests) | Backend has 88+ automated tests while frontend regressions are caught only by `tsc -b && vite build` and manual testing. | High | Medium | [frontend/](../frontend/) |
| `IMP-10` | M1 | **Live Redis integration tests** for `_SLIDING_WINDOW_LUA` and `DailyBudgetTracker` | Unit tests exercise `FakeRedis` rather than real Redis Lua/ZSET/INCRBYFLOAT semantics, leaving subtle Redis script differences unverified offline. | High | Medium | [conftest.py](../tests/conftest.py), `tests/integration/` |

### Medium Impact · Low Risk (Polish & Developer Experience)

| ID | Milestone(s) | Improvement | Problem / Trade-off (from `DEV_LOG.md`) | Impact | Risk | Target Area |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `IMP-11` | M6 | **Clickable Langfuse trace deep-link** in Right Telemetry Pane | `langfuse_trace_id` is persisted on `ArenaRun`, but users must manually search traces in Langfuse Cloud rather than clicking through from the UI. | Medium | Low | [RightTelemetryPane.tsx](../frontend/src/components/right-pane/RightTelemetryPane.tsx) |
| `IMP-12` | M2 | **Lazy ASGI `--factory` (`chunk_me.main:create_app`)** | Module-level `app = create_app()` eagerly loads `Settings()`/`.env` on import instead of deferring to Uvicorn server startup. | Medium | Low | [main.py](../src/chunk_me/main.py), [entrypoint.sh](../scripts/entrypoint.sh) |
| `IMP-13` | M5 | **Custom generation parameters (`temperature`, `max_tokens`)** in Arena UI | Backend schemas support custom `temperature`, while `ArenaControls.tsx` fixes generation defaults. | Medium | Low | [ArenaControls.tsx](../frontend/src/components/center-pane/ArenaControls.tsx) |
| `IMP-14` | M7 | **Admin spend & session telemetry endpoint** (`GET /api/v1/admin/usage`) | No API/UI visibility into current `budget:daily:{date}` spend or active non-demo session uploads for `admin` sessions. | Medium | Low | [router.py](../src/chunk_me/api/v1/router.py), [budget.py](../src/chunk_me/core/budget.py) |

### Medium Impact · Medium Risk (Data & Analytics Upgrade)

| ID | Milestone(s) | Improvement | Problem / Trade-off (from `DEV_LOG.md`) | Impact | Risk | Target Area |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `IMP-16` | M6 | **Server-side SQL aggregation endpoint** (`GET /api/v1/arena/benchmarks`) | `SessionBenchmarks.tsx` aggregates only currently loaded paginated runs in memory; sessions with 50+ historical runs miss older pages until scrolled. | Medium | Medium | [arena.py](../src/chunk_me/api/v1/arena.py), [SessionBenchmarks.tsx](../frontend/src/components/right-pane/SessionBenchmarks.tsx) |

### High / Medium / Low Impact · High Risk (V2 / High-Scale Architecture — Defer Until Scaling)

| ID | Milestone(s) | Improvement | Problem / Trade-off (from `DEV_LOG.md`) | Impact | Risk | Target Area |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `IMP-17` | M2, M4, M7 | **External distributed worker queue (ARQ / Redis Streams) & external TTL cron** | `IndexingService` (`asyncio.create_task`) and `SessionCleanupWorker` run in-process; fine for single-container `$0/mo`, but multi-replica horizontal scaling needs out-of-process job durability. | High | High | [indexing.py](../src/chunk_me/services/indexing.py), [cleanup.py](../src/chunk_me/core/cleanup.py) |
| `IMP-18` | M5, M6 | **Partial `cancelled` `ArenaRun` persistence on abort + async post-stream judge** | Aborting via **Stop** discards partial streams, and synchronous post-stream judging adds ~1–2s before `done`; changing both complicates `ArenaRun` state and SSE delivery. | Medium | High | [arena.py](../src/chunk_me/services/arena.py), [useArenaStream.ts](../frontend/src/components/center-pane/useArenaStream.ts) |
| `IMP-19` | M1 | **Per-token JWT revocation (`jti` Redis blocklist) / refresh-token rotation** | Stateless 24h JWTs cannot revoke a single compromised session token individually without rotating `JWT_SECRET_KEY` globally. | Medium | High | [security.py](../src/chunk_me/core/security.py) |
| `IMP-20` | M2 | **`asyncpg` binary `COPY` bulk chunk insertion** | Batch `INSERT` commits give smooth UI progress updates up to the current ~10 MB limit; `COPY` only pays off if multi-hundred-page PDFs are supported. | Low | High | [indexing.py](../src/chunk_me/services/indexing.py) |

---

## 4. Previously Identified Items Already Resolved in Later Milestones

| Original Note (`DEV_LOG.md`) | Resolved In | How It Was Addressed |
| :--- | :--- | :--- |
| **M2:** Exercise live Gemini embeddings end-to-end beyond unit fakes | M4, M6, M7 | Verified live via `scripts/seed_demo.py`, `--run-evals` DeepEval suite, and `.env.prod` container smoke tests. |
| **M3:** Cold-start ~21.6 MB FlashRank download from Hugging Face | M7 | Pre-baked `ms-marco-MiniLM-L-12-v2` ONNX weights into `/app/.cache/flashrank` inside [Dockerfile](../Dockerfile). |
| **M3:** Wrap retrieval stages in Langfuse child spans | M6 | Instrumented embed, RRF SQL search, and FlashRank rerank inside [observability/langfuse_client.py](../src/chunk_me/observability/langfuse_client.py) and [arena.py](../src/chunk_me/services/arena.py). |
| **M5:** Full telemetry waterfall, rank shifts & live LLM judge deferred | M6 | Shipped `ArenaEvaluator`, `eval_result` SSE streaming, and the complete [RightTelemetryPane.tsx](../frontend/src/components/right-pane/RightTelemetryPane.tsx). |
| **`IMP-01` (M4):** Hydrate pending HITL Profiler state on browser refresh | Post-M7 | Added `ProfilerAgent.get_pending_profile()`, `GET /api/v1/documents/{id}/profiler`, and automatic hydration in [LeftPane.tsx](../frontend/src/components/left-pane/LeftPane.tsx). |
| **`IMP-02` (M3):** `OR`-relaxed lexical fallback `tsquery` on 0 strict FTS hits | Post-M7 | Added `build_relaxed_or_query()` and `relaxed_sparse` CTE fallback in [retrieval.py](../src/chunk_me/services/retrieval.py). |
| **`IMP-03` (M4):** Failed index retry & stale `running` index recovery | Post-M7 | Added `POST /api/v1/indexes/{id}/retry`, UI Retry button in [IndexList.tsx](../frontend/src/components/left-pane/IndexList.tsx), and `recover_stale_indexes()` startup/periodic sweeps in [cleanup.py](../src/chunk_me/core/cleanup.py). |
| **`IMP-04` (M3):** FlashRank rerank timeout guard & startup pre-warm | Post-M7 | Added `FLASHRANK_TIMEOUT_SECONDS` (`asyncio.timeout` -> RRF fallback) in [retrieval.py](../src/chunk_me/services/retrieval.py) and `FlashRankReranker.warmup()` in [main.py](../src/chunk_me/main.py). |
| **`IMP-05` (M5/M6):** Color-coded `[n]` citation pills in Arena responses | Post-M7 | Styled verified citations emerald and out-of-range/invalid citations rose in [StreamColumn.tsx](../frontend/src/components/center-pane/StreamColumn.tsx) & [ArenaRunCard.tsx](../frontend/src/components/center-pane/ArenaRunCard.tsx). |
| **`IMP-15` (M7):** GitHub Actions CI + `linux/amd64` Docker Buildx verification | Post-M7 | Added [.github/workflows/ci.yml](../.github/workflows/ci.yml) running `ruff`, `mypy --strict`, Alembic + `pytest` (`pgvector`), Vite build, and `linux/amd64` container smoke verification. |

---

## 5. Recommended Execution Order

1. ~~**Phase 1 — Pre-Launch Quick Wins:** Implement `IMP-01`–`IMP-05`.~~ *(Completed)*
2. **Phase 2 — Production Reliability & Automated Quality:** Add `IMP-06` (trusted proxy CIDRs), `IMP-08` (pre-reserved budget accounting), `IMP-09` (Vitest/Playwright), and `IMP-10` (live Redis Lua tests). *(Completed: `IMP-15`)*
3. **Phase 3 — V2 Scale-Out (Only When Traffic Requires Replicas):** Introduce `IMP-17` (ARQ workers), `IMP-16` (SQL benchmarks endpoint), `IMP-18` (partial cancel + async eval), and `IMP-19` (JWT revocation).
