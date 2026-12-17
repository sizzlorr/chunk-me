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

## 4. Previously Resolved Items

Previously completed items (`IMP-01`–`IMP-08`, `IMP-10`–`IMP-16`, and Security Audit `H-1`–`H-3`) are documented with full architectural context and verification notes in [DEV_LOG.md](DEV_LOG.md).

---

## 5. Recommended Execution Order

1. ~~**Phase 1 — Pre-Launch Quick Wins:** Implement `IMP-01`–`IMP-05`.~~ *(Completed)*
2. **Phase 2 — Production Reliability & Automated Quality:** ~~`IMP-06`, `IMP-07`, `IMP-08`, `IMP-10`, `IMP-11`, `IMP-12`, `IMP-14`, `IMP-15`, `IMP-16`~~ *(Completed)*; remaining: `IMP-09` (Vitest/Playwright frontend test suite).
3. **Phase 2B — Security Audit Medium & Low Hardening:** `IMP-23` (CSP/HSTS headers), `IMP-21` (`PUBLIC_BASE_URL` / Host allowlist), `IMP-22` (sanitize `/health` + `/livez`), `IMP-25` (`ADMIN_PASSCODE` min length + admin TTL), `IMP-24` (prompt delimiters + `ReactMarkdown` image/URL guardrails), and `IMP-26`–`IMP-28` (upload JSON cap, error sanitization / SQL bind param, Cloud Run XFF log check).
4. **Phase 3 — V2 Scale-Out (Only When Traffic Requires Replicas):** Introduce `IMP-17` (ARQ workers), `IMP-18` (partial cancel + async eval), and `IMP-19` (JWT revocation).
