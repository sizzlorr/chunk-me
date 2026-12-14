# Local E2E Smoke Suite (`chunk_me`)

Run this procedure during `ship` Step 3 inside the feature worktree.

---

## 1. Prerequisite Check (Postgres & Redis)

Probe TCP connectivity for local Postgres and Redis (default `127.0.0.1:5432` and `127.0.0.1:6379`, or the host/port configured in `.env`):

```bash
uv run python -c "
import socket
for name, port in [('postgres', 5432), ('redis', 6379)]:
    with socket.socket() as s:
        s.settimeout(0.5)
        try:
            s.connect(('127.0.0.1', port))
            print(f'{name}: reachable')
        except OSError as exc:
            raise SystemExit(f'{name}:{port} unreachable: {exc}')
"
```

If either service is unreachable, **skip** the live Playwright E2E suite cleanly and record `"Start local Postgres + Redis (docker compose up -d) and re-run E2E smoke test"` in the Remaining Action Items.

---

## 2. Database Migration & Daemon Startup

1. Apply migrations in the worktree:
   ```bash
   uv run alembic upgrade head
   ```
2. Start **FastAPI** as a daemon (`IsDaemon: true`, `WaitMsBeforeAsync: 1000`):
   ```bash
   uv run uvicorn chunk_me.main:app --host 127.0.0.1 --port 8000
   ```
3. Start **Vite frontend** as a daemon (`IsDaemon: true`, `WaitMsBeforeAsync: 1000`):
   ```bash
   cd frontend && npm run dev -- --host 127.0.0.1 --port 5173
   ```
4. Poll HTTP readiness (up to ~15s) before opening the browser:
   ```bash
   curl -fsS http://127.0.0.1:8000/api/v1/health
   curl -fsS http://127.0.0.1:5173/ >/dev/null
   ```

---

## 3. Playwright MCP Verification Checklist

Use the Playwright MCP tools (`browser_navigate`, `browser_snapshot`, `browser_fill_form`, `browser_click`, `browser_console_messages`, `browser_network_requests`, `browser_close`):

1. **Public Results Route:** Navigate to `http://127.0.0.1:5173/results` (or verify route loads without auth error).
2. **Passcode Gate -> Workbench:** Navigate to `http://127.0.0.1:5173/`, enter the configured local `DEMO_PASSCODE` (from `.env`, default `chunkme-demo` in `.env.example`), submit, and verify the Workbench UI renders.
3. **Feature Smoke Check:** Exercise the primary UI/API surface introduced or modified by the current feature (using `browser_snapshot` + `browser_click` / `browser_network_requests` to verify expected status codes `2xx`).
4. **Console & Network Cleanliness:** Call `browser_console_messages` and verify zero uncaught `error` logs or unexpected `5xx` responses.

---

## 4. Mandatory Teardown

Always execute cleanup even if a Playwright step fails:

1. Call `browser_close` to close the Playwright browser session.
2. Call `manage_task` (`Action: "kill"`) on both the FastAPI and Vite daemon task IDs.
3. Confirm ports `8000` and `5173` are no longer bound.
