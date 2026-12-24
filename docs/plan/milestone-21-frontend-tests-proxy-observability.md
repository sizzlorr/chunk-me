← [Master Plan](../PLAN.md) · [Prev: M20](milestone-20-modular-refactoring.md) · [Next: M22](milestone-22-agent-governance-metrics.md)

# Milestone 21: Automated Frontend Test Suite & Proxy Client-IP Observability

### Goal & Scope
Consolidate the two remaining actionable items from the retired `docs/IMPROVEMENTS.md` backlog (`IMP-09` and `IMP-28`) into a focused hardening milestone:
1. **Automated Frontend Test Suite (`IMP-09`):** Add dev-only `vitest` unit tests covering pure frontend logic modules (post-Milestone 20 decompositions) plus an opt-in Playwright E2E smoke test targeting a running server. This also installs the Vitest runner needed by planned [Milestone 12](milestone-12-chunk-highlighting.md).
2. **Proxy Client-IP Observability (`IMP-28`):** Expose the resolved client IP from `rate_limit.py` as a public helper, bind `client_ip` (and optional `peer_ip`) into `structlog.contextvars` in HTTP middleware, log `client_ip` on rate-limit rejections, warn on production wildcard `TRUSTED_PROXY_CIDRS`, and document the Cloud Run post-deploy `X-Forwarded-For` verification check.

Zero database schema changes, zero production Docker runtime bloat, and Baseline-First RAG invariants remain untouched.

### Dependencies & Guardrails
- **Dev-only frontend test tooling:** Add `vitest` and `@playwright/test` strictly to `frontend/package.json` `devDependencies`; neither enters the production static bundle served by FastAPI.
- **Zero new Python runtime dependencies & zero Alembic migrations:** All backend observability changes use existing `structlog` and standard library primitives.
- **Strict typing & build parity:** Maintain `tsc -b && vite build` (`strict: true`) on the frontend and `mypy --strict` across `src/chunk_me/`.
- **Safe proxy trust defaults:** Keep `TRUSTED_PROXY_CIDRS` strictly scoped (never `*` in production) and preserve the `_client_ip_from_request` alias in `src/chunk_me/core/rate_limit.py` for backwards compatibility.
- **SSE client constraint:** Extracting `sseParser.ts` preserves native `fetch()` + `ReadableStream` SSE parsing (never `EventSource`).

### File Tree
```text
chunk_me/
├── docs/
│   └── DEPLOYMENT.md                                         # Post-Deploy Cloud Run Proxy IP Verification checklist
├── frontend/
│   ├── package.json                                          # Add dev-only vitest, @playwright/test & test/test:watch/test:e2e scripts
│   ├── vitest.config.ts                                      # Vitest configuration (Node environment for pure TS modules)
│   ├── playwright.config.ts                                  # Opt-in Playwright E2E smoke config driven by PLAYWRIGHT_BASE_URL
│   ├── e2e/
│   │   └── smoke.spec.ts                                     # /results public load, passcode login, demo docs & zero console errors
│   └── src/
│       ├── components/
│       │   ├── center-pane/
│       │   │   ├── sseParser.ts                              # Pure parseSseBlock + SseHttpError extracted from useArenaStream.ts
│       │   │   ├── sseParser.test.ts                         # Vitest unit tests for SSE framing, comments, multiline data & CRLF
│       │   │   ├── useArenaStream.ts                         # Import shared parseSseBlock from sseParser.ts
│       │   │   └── batch-runner/
│       │   │       └── batchImport.test.ts                   # Vitest tests for JSON/line import, filename filtering, abstention tags & caps
│       │   ├── left-pane/
│       │   │   └── strategy-form/
│       │   │       └── validation.test.ts                    # Vitest tests for parseSeparatorsInput & validateConfig across 4 strategies
│       │   └── results/
│       │       └── parser/
│       │           └── parseResultsJson.test.ts              # Vitest tests for Langfuse/batch/native parsers, taxonomy, aggregation & CSV export
│       └── utils/
│           ├── safeMarkdown.test.ts                          # Vitest tests for URL protocol allowlists, #cite-n & // blocking
│           └── pipelineConfig.test.ts                        # Vitest tests for createSideConfig, advanced tags & tooltip formatting
├── src/
│   └── chunk_me/
│       ├── core/
│       │   └── rate_limit.py                                 # Public resolve_client_ip(), keep _client_ip_from_request alias, 429 warning w/ client_ip
│       ├── middleware.py                                     # Bind client_ip & optional peer_ip into structlog.contextvars
│       └── lifespan.py                                       # Startup warning if app_env == "production" and "*" in trusted_proxy_cidrs
└── tests/
    └── unit/
        └── test_rate_limit.py                                # Multi-hop X-Forwarded-For, spoofing resistance, structlog binding & wildcard warning
```

### Core Components & Contracts

1. **Vitest Unit Test Foundation (`IMP-09A`):**
   - Configure `frontend/vitest.config.ts` with `test` scripts in `frontend/package.json` (`"test": "vitest run"`, `"test:watch": "vitest"`).
   - Extract `parseSseBlock` from `frontend/src/components/center-pane/useArenaStream.ts` into `frontend/src/components/center-pane/sseParser.ts` without changing runtime behavior.
   - Author 6 focused pure-logic unit test suites:
     - `sseParser.test.ts`: standard `event:`/`data:` frames, CRLF (`\r\n`) boundaries, heartbeat comment lines (`:`), multi-line `data:` concatenation, default `"message"` event name, and empty/comment-only block filtering.
     - `validation.test.ts`: `parseSeparatorsInput` (valid JSON arrays, empty arrays, non-strings, invalid JSON) and `validateConfig` boundary checks for `recursive`, `parent_child`, `semantic`, and `markdown` strategies.
     - `batchImport.test.ts`: `parseBatchJsonImport` for string arrays, exported eval cases, single-object payloads, active-filename filtering with fallback notices, `expect_abstention` / `abstention_probe` tagging, `MAX_BATCH_QUERIES` capping, and malformed JSON errors.
     - `parseResultsJson.test.ts`: `parseResultsPayload` across native benchmark, batch scorecard, and Langfuse row formats; failure taxonomy classification; suite aggregation & cost totals; and `buildCsvExport` formula/quote escaping.
     - `safeMarkdown.test.ts`: `sanitizeExternalHttpUrl` and `safeMarkdownUrlTransform` allowing `http:`, `https:`, `mailto:`, and `#cite-<n>` while rejecting `javascript:`, `data:`, protocol-relative `//`, and malformed URLs.
     - `pipelineConfig.test.ts`: `createSideConfig` default preservation and overrides, `formatChunkingAdvancedTags` across strategies and M14/M15 opt-in flags, and `formatRetrievalTooltip` cost/timeout formatting.
   - Note: Reuses the exact `vitest` setup required by planned [Milestone 12](milestone-12-chunk-highlighting.md) (`chunkHighlighter.test.ts`).

2. **Opt-In Playwright E2E Smoke Suite (`IMP-09B`):**
   - Configure `frontend/playwright.config.ts` and `"test:e2e": "playwright test"` in `frontend/package.json`, reading `PLAYWRIGHT_BASE_URL` (default `http://127.0.0.1:8080`).
   - Add `frontend/e2e/smoke.spec.ts` verifying:
     - `/results` renders publicly without auth and loads report data without console/page errors.
     - `/` displays the passcode login gate; signing in with the configured test/demo passcode opens the Workbench and displays pre-seeded demo documents.
     - Zero uncaught `pageerror` or `console.error` events across the smoke flow.
   - Kept opt-in (not invoked inside default `npm test` or `pytest`) so CI/local offline runs remain fast and deterministic.

3. **Proxy Client-IP Observability & Verification (`IMP-28`):**
   - **Public Resolver (`src/chunk_me/core/rate_limit.py`):** Promote `_client_ip_from_request` to public `resolve_client_ip(request, trusted_proxy_cidrs=...)` and retain `_client_ip_from_request = resolve_client_ip` for backward compatibility.
   - **Rate-Limit Rejection Logging (`src/chunk_me/core/rate_limit.py`):** Emit a structured `rate_limit_exceeded` warning including `key`, `limit`, `window_seconds`, `retry_after_seconds`, and `client_ip` when returning HTTP `429` (keeping `peer_host` / `client_ip` safe from log injection).
   - **Request Context Binding (`src/chunk_me/middleware.py`):** In `request_context_and_security_headers`, resolve `client_ip` via `resolve_client_ip(request, trusted_proxy_cidrs=settings.trusted_proxy_cidrs)` and bind `client_ip` (plus `peer_ip` when it differs from `client_ip`) into `structlog.contextvars`.
   - **Production Wildcard Guard (`src/chunk_me/lifespan.py`):** Log a high-visibility `trusted_proxy_cidrs_wildcard_enabled` warning on startup if `settings.app_env == "production"` and `"*"` is present in `settings.trusted_proxy_cidrs`.
   - **Unit Tests (`tests/unit/test_rate_limit.py`):** Verify multi-hop Cloud Run `X-Forwarded-For` traversal from right to left across trusted proxy CIDRs, spoofing resistance when the peer IP is untrusted, `structlog` `client_ip`/`peer_ip` binding in middleware, `rate_limit_exceeded` warning fields, and the production wildcard-CIDR startup warning.
   - **Post-Deploy Verification (`docs/DEPLOYMENT.md`):** Add a short Cloud Run verification section showing the `gcloud run services logs read` command to confirm `client_ip` resolves to the real end-user IP behind Google Frontend while keeping `TRUSTED_PROXY_CIDRS` strictly scoped (never `*`).

### Verification Steps & Definition of Done
1. `cd frontend && npm test` -> all 6 Vitest unit test suites pass.
2. `cd frontend && npm run build` -> passes `tsc -b && vite build` with 0 TypeScript errors.
3. `PLAYWRIGHT_BASE_URL=http://127.0.0.1:8080 cd frontend && npm run test:e2e` -> passes when a live server and Playwright browser are available (or documented as skipped with reason when offline).
4. `uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest -v` -> all backend checks and new proxy-IP tests pass.
5. Append Milestone 21 entry to `docs/DEV_LOG.md` and mark Milestone 21 `Done` in `docs/PLAN.md`.
