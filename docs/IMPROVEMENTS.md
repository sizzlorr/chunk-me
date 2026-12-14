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
| **High Impact** | **Quick Wins — Do First** (`IMP-23` open; `IMP-01` – `IMP-05` **Resolved**) | **Strategic Hardening** (`IMP-09` open; `IMP-06` – `IMP-08`, `IMP-10` **Resolved**) | **V2 Scale-Out** (`IMP-17`) |
| **Medium Impact** | **Polish & DX** (`IMP-21`, `IMP-22`, `IMP-25` open; `IMP-11` – `IMP-15` **Resolved**) | **Analytics & Prompt Guardrails** (`IMP-24` open; `IMP-16` **Resolved**) | **Complex Lifecycle Changes** (`IMP-18`, `IMP-19`) |
| **Low Impact** | **Security Hardening** (`IMP-26`, `IMP-27`, `IMP-28` open) | — | **Defer Until >10 MB Scale** (`IMP-20`) |

---

## 3. Master Improvements Table (Split by Impact & Risk)

### High Impact · Low Risk (Quick Wins — Open & Resolved)

| ID | Milestone(s) | Improvement | Problem / Trade-off | Impact | Risk | Target Area |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `IMP-23` | Security Audit (`M-3`) | **Defense-in-depth HTTP security headers (`Content-Security-Policy`, `Strict-Transport-Security`, `Permissions-Policy`)** | Bearer JWTs live in `sessionStorage` for iframe compatibility; adding `CSP` (`default-src 'self'`, `script-src 'self'`, `img-src 'self' data:`, `connect-src 'self'`, `object-src 'none'`, `base-uri 'self'`, and conditional `frame-ancestors`), `HSTS` in production, and `Permissions-Policy` limits blast radius if a future XSS bug appears. | High | Low | [main.py](../src/chunk_me/main.py) |

*Previously completed Phase 1 Quick Wins (`IMP-01`–`IMP-05`) are listed in Section 4 below.*

### High Impact · Medium Risk (Strategic Hardening — Remaining)

| ID | Milestone(s) | Improvement | Problem / Trade-off (from `DEV_LOG.md`) | Impact | Risk | Target Area |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `IMP-09` | M4 | **Automated frontend test suite** (Vitest for `StrategyForm`/SSE parser + Playwright E2E smoke tests) | Backend has 120+ automated tests while frontend regressions are caught only by `tsc -b && vite build` and manual testing. | High | Medium | [frontend/](../frontend/) |

### Medium Impact · Low Risk (Security & Operational Hardening — Open)

| ID | Milestone(s) | Improvement | Problem / Trade-off | Impact | Risk | Target Area |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `IMP-21` | Security Audit (`M-1`) | **Strict `PUBLIC_BASE_URL` / `Host` header allowlist for SEO metadata, `robots.txt`, and `sitemap.xml`** | `_resolve_public_origin` trusts `X-Forwarded-Host` / `X-Forwarded-Proto` without checking `trusted_proxy_cidrs` or an allowed host list; an explicit `PUBLIC_BASE_URL` (or host allowlist) prevents web cache poisoning via canonical/OG/sitemap URLs. | Medium | Low | [main.py](../src/chunk_me/main.py), [config.py](../src/chunk_me/core/config.py) |
| `IMP-22` | Security Audit (`M-2`) | **Sanitize `/api/v1/health` error details, add short TTL cache/rate-limit, and separate `/livez`** | Public `/api/v1/health` exposes raw exception strings (potentially leaking DB/Redis hostnames or driver info) and runs uncached Postgres/Redis probes on every hit, waking Neon compute; sanitize error details in `production`, cache probes for 5–10s (or IP-limit), and expose a dependency-free `/livez`. | Medium | Low | [health.py](../src/chunk_me/api/v1/health.py), [database.py](../src/chunk_me/core/database.py), [redis.py](../src/chunk_me/core/redis.py) |
| `IMP-25` | Security Audit (`M-5`) | **Enforce minimum `ADMIN_PASSCODE` length (`>= 12`) in production & shorter admin JWT TTL** | `validate_production_secrets()` enforces `len(demo_passcode) >= 8` but does not validate `admin_passcode` length when set, and admin tokens share the 24h `jwt_ttl_hours` default (see also `IMP-19` for per-token revocation). | Medium | Low | [config.py](../src/chunk_me/core/config.py), [security.py](../src/chunk_me/core/security.py) |

*Previously completed Polish & DX items (`IMP-11`–`IMP-15`) are listed in Section 4 below.*

### Medium Impact · Medium Risk (Guardrails & Prompt Security — Open)

| ID | Milestone(s) | Improvement | Problem / Trade-off | Impact | Risk | Target Area |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `IMP-24` | Security Audit (`M-4`) | **Indirect prompt-injection delimiters (`<untrusted_context>`) + `ReactMarkdown` external `<img>`/URL protocol guardrails** | Uploaded document text and model outputs are interpolated without XML boundary tags or explicit untrusted-data framing across RAG, Profiler, Query Generator, and `ArenaEvaluator`, and `ReactMarkdown` currently permits external markdown image beacons and arbitrary link schemes. | Medium | Medium | [arena.py](../src/chunk_me/services/arena.py), [evaluator.py](../src/chunk_me/services/evaluator.py), [profiler.py](../src/chunk_me/agents/profiler.py), [StreamColumn.tsx](../frontend/src/components/center-pane/StreamColumn.tsx), [ResultsReportPage.tsx](../frontend/src/components/results/ResultsReportPage.tsx) |

*`IMP-16` (Server-side mode-aware SQL benchmarks) has been implemented and moved to Section 4 below.*

### Low Impact · Low Risk (Minor Hardening — Open)

| ID | Milestone(s) | Improvement | Problem / Trade-off | Impact | Risk | Target Area |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `IMP-26` | Security Audit (`L-1`) | **Client-side JSON upload size cap (`<= 10 MB`) on `/results`** | Dropping or selecting a very large `.json` file on `/results` triggers `file.text()` + `JSON.parse()` without a size guard, risking browser tab freezes. | Low | Low | [ResultsReportPage.tsx](../frontend/src/components/results/ResultsReportPage.tsx) |
| `IMP-27` | Security Audit (`L-2`, `L-3`) | **Sanitize `QueryGenerationError` HTTP 503 messages & bind-parameterize `mode` in `_build_leaderboard_sql`** | Route `/suggest-questions` returns raw `str(exc)` instead of passing through `sanitize_fallback_reason(...)`, and `_build_leaderboard_sql` interpolates `mode` via f-string (currently hardcoded literals) instead of a `:mode` bind param. | Low | Low | [documents.py](../src/chunk_me/api/v1/documents.py), [arena.py](../src/chunk_me/api/v1/arena.py) |
| `IMP-28` | Security Audit (`L-4`) | **Verify Cloud Run `X-Forwarded-For` resolved IP in production logs (`trusted_proxy_cidrs`)** | Confirm `request.client.host` after Uvicorn `--proxy-headers` resolves to the real end-user IP behind Google Frontend and keep `TRUSTED_PROXY_CIDRS` strictly scoped (never `*`). | Low | Low | [rate_limit.py](../src/chunk_me/core/rate_limit.py), [entrypoint.sh](../scripts/entrypoint.sh) |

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
| **`IMP-13` (M5):** Custom `temperature` & `max_tokens` in Arena UI | M8A/M8B | Added `temperature` and `max_tokens` controls in [SidePipelineConfig](../src/chunk_me/schemas/arena.py) and [PipelineConfigDrawer.tsx](../frontend/src/components/center-pane/PipelineConfigDrawer.tsx) with per-model `supports_temperature` guards. |
| **`IMP-06` (M1):** Trusted proxy CIDR validation (`TRUSTED_PROXY_CIDRS`) | Post-M8 Batch 1 | Added `TRUSTED_PROXY_CIDRS` validation in [config.py](../src/chunk_me/core/config.py), right-to-left `X-Forwarded-For` extraction in [rate_limit.py](../src/chunk_me/core/rate_limit.py), and scoped `--forwarded-allow-ips` in [entrypoint.sh](../scripts/entrypoint.sh). |
| **`IMP-07` (M1):** Degraded-mode in-memory sliding-window fallback | Post-M8 Batch 1 | Added bounded `InMemorySlidingWindowRateLimiter` for non-LLM routes (`X-RateLimit-Degraded: memory`) while keeping `fail_closed=True` (`503`) on AI/embedding routes. |
| **`IMP-08` (M7):** Redis advisory pre-reservation (`INCRBYFLOAT` hold + reconcile) | Post-M8 Batch 1 | Added `_RESERVE_BUDGET_LUA` and `_RECONCILE_BUDGET_LUA` in [budget.py](../src/chunk_me/core/budget.py) and wired `try/finally` settlement in [arena.py](../src/chunk_me/services/arena.py) and [embeddings.py](../src/chunk_me/services/embeddings.py). |
| **`IMP-10` (M1):** Live Redis integration tests + CI service | Post-M8 Batch 1 | Added [test_redis_rate_limit_budget.py](../tests/integration/test_redis_rate_limit_budget.py) and a `redis:7-alpine` service in [.github/workflows/ci.yml](../.github/workflows/ci.yml). |
| **`IMP-11` (M6):** Clickable Langfuse trace deep-link in Right Telemetry Pane | Post-M8 Batch 2 | Added `langfuse_project_id` + `build_langfuse_trace_url()`, emitted `langfuse_trace_url` on `ArenaRunRead` & `done` SSE events, and rendered Copy + `Open in Langfuse` controls in [RightTelemetryPane.tsx](../frontend/src/components/right-pane/RightTelemetryPane.tsx). |
| **`IMP-16` (M6):** Server-side mode-aware SQL benchmarks endpoint | Post-M8 Batch 2 | Added `GET /api/v1/arena/benchmarks` in [arena.py](../src/chunk_me/api/v1/arena.py) separating `model_comparison` and `strategy_comparison` leaderboards across all persisted session runs, wired into [SessionBenchmarks.tsx](../frontend/src/components/right-pane/SessionBenchmarks.tsx). |
| **`IMP-12` (M2):** Lazy ASGI `--factory` (`chunk_me.main:create_app`) | Post-M8 Batch 3 | Removed eager module-level `app = create_app()` in [main.py](../src/chunk_me/main.py) and switched `run()`, [entrypoint.sh](../scripts/entrypoint.sh), and [README.md](../README.md) to `--factory chunk_me.main:create_app`. |
| **`IMP-14` (M7):** Admin spend & session telemetry endpoint | Post-M8 Batch 3 | Added `require_admin_session`, `GET /api/v1/admin/usage` ([admin.py](../src/chunk_me/api/v1/admin.py)), and a click-to-refresh admin spend/docs pill in [Header.tsx](../frontend/src/components/Header.tsx). |
| **Security Audit (`H-1`):** Unbounded upload buffering & uncapped PDF parsing | Post-M13 Hardening | Added streaming `_read_upload_bounded()` + `Content-Length` pre-check in [documents.py](../src/chunk_me/api/v1/documents.py) and `max_pdf_pages` / `pdf_parse_timeout_seconds` (`PdfTooManyPagesError`, `PdfParseTimeoutError`) in [parser.py](../src/chunk_me/services/parser.py). |
| **Security Audit (`H-2`):** Fail-open daily budget & unmetered LLM/embedding endpoints | Post-M13 Hardening | Enabled `fail_closed=True` for `DailyBudgetTracker` in `production`, metered LLM spend in [profiler.py](../src/chunk_me/agents/profiler.py) & [query_generator.py](../src/chunk_me/services/query_generator.py), and added `require_daily_budget` + fail-closed rate limits on `POST /documents/{id}/retrieve` ([retrieval.py](../src/chunk_me/api/v1/retrieval.py)). |
| **Security Audit (`H-3`):** Per-session rate-limit bypass via repeated demo passcode login | Post-M13 Hardening | Tightened `/auth/login` to `6/min` fail-closed ([auth.py](../src/chunk_me/api/v1/auth.py)), added secondary fail-closed IP rate limits across expensive routes ([documents.py](../src/chunk_me/api/v1/documents.py), [indexes.py](../src/chunk_me/api/v1/indexes.py), [arena.py](../src/chunk_me/api/v1/arena.py)), and enforced `max_demo_session_documents` on non-admin uploads. |

---

## 5. Recommended Execution Order

1. ~~**Phase 1 — Pre-Launch Quick Wins:** Implement `IMP-01`–`IMP-05`.~~ *(Completed)*
2. **Phase 2 — Production Reliability & Automated Quality:** ~~`IMP-06`, `IMP-07`, `IMP-08`, `IMP-10`, `IMP-11`, `IMP-12`, `IMP-14`, `IMP-15`, `IMP-16`~~ *(Completed)*; remaining: `IMP-09` (Vitest/Playwright frontend test suite).
3. **Phase 2B — Security Audit Medium & Low Hardening:** `IMP-23` (CSP/HSTS headers), `IMP-21` (`PUBLIC_BASE_URL` / Host allowlist), `IMP-22` (sanitize `/health` + `/livez`), `IMP-25` (`ADMIN_PASSCODE` min length + admin TTL), `IMP-24` (prompt delimiters + `ReactMarkdown` image/URL guardrails), and `IMP-26`–`IMP-28` (upload JSON cap, error sanitization / SQL bind param, Cloud Run XFF log check).
4. **Phase 3 — V2 Scale-Out (Only When Traffic Requires Replicas):** Introduce `IMP-17` (ARQ workers), `IMP-18` (partial cancel + async eval), and `IMP-19` (JWT revocation).
