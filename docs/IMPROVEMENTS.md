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
| **High Impact** | **Quick Wins — Do First** (`IMP-01`–`IMP-05`, `IMP-23` **Resolved**) | **Strategic Hardening** (`IMP-09` open; `IMP-06`–`IMP-08`, `IMP-10` **Resolved**) | **V2 Scale-Out** (`IMP-17`) |
| **Medium Impact** | **Polish & DX** (`IMP-11`–`IMP-15`, `IMP-21`, `IMP-22`, `IMP-25` **Resolved**) | **Analytics & Prompt Guardrails** (`IMP-16`, `IMP-24` **Resolved**) | **Complex Lifecycle Changes** (`IMP-18`, `IMP-19`) |
| **Low Impact** | **Security Hardening** (`IMP-28` open; `IMP-26`, `IMP-27` **Resolved**) | — | **Defer Until >10 MB Scale** (`IMP-20`) |

---

## 3. Master Improvements Table (Split by Impact & Risk)

### High Impact · Medium Risk (Strategic Hardening — Open)

| ID | Milestone(s) | Improvement | Problem / Trade-off (from `DEV_LOG.md`) | Impact | Risk | Target Area |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `IMP-09` | M4 | **Automated frontend test suite** (Vitest for `StrategyForm`/SSE parser + Playwright E2E smoke tests) | Backend has 120+ automated tests while frontend regressions are caught only by `tsc -b && vite build` and manual testing. | High | Medium | [frontend/](../frontend/) |

### Low Impact · Low Risk (Post-Deploy Operational Check — Open)

| ID | Milestone(s) | Improvement | Problem / Trade-off | Impact | Risk | Target Area |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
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

Previously completed items (`IMP-01`–`IMP-08`, `IMP-10`–`IMP-16`, Security Audit `H-1`–`H-3`, and the Security Hardening Bundle `IMP-21`–`IMP-27`) are documented in [DEV_LOG.md](DEV_LOG.md) and the codebase.

---

## 5. Recommended Execution Order

1. ~~**Phase 1 — Pre-Launch Quick Wins:** Implement `IMP-01`–`IMP-05`.~~ *(Completed)*
2. ~~**Phase 2A — Production Reliability & Observability:** Implement `IMP-06`, `IMP-07`, `IMP-08`, `IMP-10`, `IMP-11`, `IMP-12`, `IMP-14`, `IMP-15`, `IMP-16`.~~ *(Completed)*
3. ~~**Phase 2B — Security Hardening Bundle:** Implement `IMP-21`–`IMP-27`.~~ *(Completed)*
4. **Next — Automated Frontend Logic Tests & Post-Deploy Check:** `IMP-09` (Vitest for frontend logic/SSE parsing) and `IMP-28` (verify Cloud Run `X-Forwarded-For` IP logging after deploy).
5. **Phase 3 — V2 Scale-Out (Only When Traffic Requires Replicas):** Introduce `IMP-17` (ARQ workers), `IMP-18` (partial cancel + async eval), and `IMP-19` (JWT revocation).
