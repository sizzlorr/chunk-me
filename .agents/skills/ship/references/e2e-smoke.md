# Local E2E Smoke Suite (`chunk_me`)

Run this procedure during `ship` Step 3 from the repository root.

---

## 1. Prerequisite Check (Postgres & Redis)

Probe TCP connectivity for the configured Postgres and Redis targets (resolved via `get_settings()`, falling back to `127.0.0.1:5432` and `127.0.0.1:6379`). If the sandbox blocks `uv` or localhost/network sockets, retry this single probe command with `BypassSandbox: true`:

```bash
uv run python -c "
import socket
from urllib.parse import urlparse
from chunk_me.core.config import get_settings

s = get_settings()
db = urlparse(s.database_url.get_secret_value())
rd = urlparse(s.redis_url.get_secret_value())
targets = [
    ('postgres', db.hostname or '127.0.0.1', db.port or 5432),
    ('redis', rd.hostname or '127.0.0.1', rd.port or 6379),
]
for name, host, port in targets:
    with socket.socket() as sock:
        sock.settimeout(2.0)
        try:
            sock.connect((host, port))
            print(f'{name}: reachable ({host}:{port})')
        except OSError as exc:
            raise SystemExit(f'{name}:{host}:{port} unreachable: {exc}')
"
```

If either service is unreachable, **skip** the live E2E suite cleanly, record `SKIPPED (Postgres/Redis not running locally)`, add `"Start local Postgres + Redis (docker compose up -d) and re-run E2E smoke test"` to the Remaining Action Items in Step 7, and continue `ship` Steps 4–7.

---

## 2. Dynamic Free Port & Single-Server Static SPA Startup

Do **not** assume ports `8000` or `5173` are free (developer dev servers may already bind them), and do **not** start the Vite dev server (Step 2 already ran `cd frontend && npm run build`, and Vite HMR WebSockets / hardcoded `localhost:8000` proxy cause port/hang conflicts).

0. **Pre-check:** Call `manage_task` (`Action: "list"`) to confirm no leftover FastAPI E2E daemon task from an earlier attempt is still running; if one exists, run **Section 5 (Mandatory Teardown)** before proceeding.
1. Pick an unbound localhost port starting from `8010` (`8010..8099`), logging any occupied ports so leaked servers from previous runs are surfaced rather than silently bypassed:
   ```bash
   uv run python -c "
   import socket
   import sys
   for port in range(8010, 8100):
       with socket.socket() as s:
           try:
               s.bind(('127.0.0.1', port))
               print(port)
               break
           except OSError:
               print(f'Skipping occupied port {port}', file=sys.stderr)
               continue
   else:
       raise SystemExit('No free port in 8010..8099')
   "
   ```
2. Apply migrations:
   ```bash
   uv run alembic upgrade head
   ```
3. Start **one** FastAPI daemon serving the freshly built SPA directly (`IsDaemon: true`, `WaitMsBeforeAsync: 1000`):
   ```bash
   SERVE_STATIC=true STATIC_DIR=frontend/dist FLASHRANK_PREWARM=false uv run uvicorn chunk_me.main:app --host 127.0.0.1 --port <PORT>
   ```
   > **Note:** `uv run uvicorn ...` runs as a multi-process wrapper (`shell -> uv -> python/uvicorn`). Killing the background task wrapper alone can leave the child `uvicorn` process alive, so teardown must verify `<PORT>` is actually released and clean up any surviving child `uvicorn` PID.

---

## 3. Mandatory Bounded HTTP + API Pre-flight (Before Playwright MCP)

Run bounded `curl --max-time 5 -fsS` checks against the running server before touching Playwright MCP:

1. Health & static routes:
   ```bash
   curl --max-time 5 -fsS http://127.0.0.1:<PORT>/api/v1/health
   curl --max-time 5 -fsS http://127.0.0.1:<PORT>/results >/dev/null
   curl --max-time 5 -fsS http://127.0.0.1:<PORT>/data/results.json >/dev/null
   curl --max-time 5 -fsS http://127.0.0.1:<PORT>/ >/dev/null
   ```
   Verify `/api/v1/health` returns HTTP 200 with `"status":"ok"`.
2. Live auth + documents API check (via `get_settings()`, never reading `.env` with shell text tools or printing the passcode/token):
   ```bash
   uv run python -c "
   import json, urllib.request
   from chunk_me.core.config import get_settings
   passcode = get_settings().demo_passcode.get_secret_value()
   login_req = urllib.request.Request(
       'http://127.0.0.1:<PORT>/api/v1/auth/login',
       data=json.dumps({'passcode': passcode}).encode(),
       headers={'Content-Type': 'application/json'},
   )
   with urllib.request.urlopen(login_req, timeout=5) as resp:
       assert resp.status == 200, f'login failed: {resp.status}'
       token = json.loads(resp.read())['access_token']
   docs_req = urllib.request.Request(
       'http://127.0.0.1:<PORT>/api/v1/documents',
       headers={'Authorization': f'Bearer {token}'},
   )
   with urllib.request.urlopen(docs_req, timeout=5) as resp:
       assert resp.status == 200, f'documents failed: {resp.status}'
       print('auth+documents ok:', resp.status)
   "
   ```

If any pre-flight check fails or times out, stop immediately, run **Section 5 (Mandatory Teardown)** in full (including port-release verification and orphaned-child cleanup), and report the exact failure — do **not** invoke Playwright against an unhealthy server.

---

## 4. Hang-Proof Playwright MCP Verification Checklist

**Never call bare `browser_navigate` for initial navigation**, because Playwright MCP's `browser_navigate` has no `timeout` or `waitUntil` option and can hang indefinitely on `load` or a locked Chromium user-data profile.

Instead, use `browser_run_code_unsafe` with explicit hard timeouts (`{ waitUntil: "domcontentloaded", timeout: 15000 }`):

1. Attach `page.on("pageerror", ...)` and `page.on("console", ...)` error collectors (filtering console `type() === "error"`).
2. **Public Results Route:** Navigate to `http://127.0.0.1:<PORT>/results` with `{ waitUntil: "domcontentloaded", timeout: 15000 }`, wait for the benchmark heading / dataset load (`timeout: 15000`), and verify zero console/page errors.
3. **Passcode Gate -> Workbench:** Navigate to `http://127.0.0.1:<PORT>/` with `{ waitUntil: "domcontentloaded", timeout: 15000 }`, seed `sessionStorage` (`chunkme_jwt`, `chunkme_session_id`, `chunkme_role`) from an in-memory `get_settings().demo_passcode.get_secret_value()` login (never printing the passcode or reading `.env` with shell text tools), reload `/`, and wait for the Workbench UI to render (`timeout: 15000`). (If verifying the LoginGate form itself, submit via the UI using the in-memory `get_settings()` value.)
4. **Feature Smoke Check:** Exercise the primary UI/API surface introduced or modified by the current feature and verify zero uncaught `error` console logs, zero `pageerror` events, and zero unexpected `5xx` responses.

**Graceful Fallback if Playwright MCP Is Locked/Unavailable:**
If Playwright MCP fails to launch/connect (for example, Chromium user-data profile locked by a stalled browser process) or throws a transport error, do **not** hang or retry in a loop. Record the live HTTP/API smoke check as `PASSED`, record Playwright browser E2E as `SKIPPED (Playwright MCP unavailable/locked: <exact error>)`, add remediation (e.g., closing stalled Playwright Chromium processes or clearing its profile lock) to Remaining Action Items, run Mandatory Teardown below, and continue `ship` Steps 4–7.

---

## 5. Mandatory Teardown

Always execute cleanup across **all** paths (pass, pre-flight failure, Playwright lock/error, or workflow abort):

1. Call `browser_close` (best-effort). Ignore errors only if Playwright was never opened; if live Playwright was invoked and `browser_close` fails (e.g., locked or stalled Chromium), do **not** silently swallow it — record the exact error and manual remediation in Remaining Action Items (never run broad `pkill` against user browsers).
2. Call `manage_task` (`Action: "kill"`) on the started FastAPI daemon task ID.
3. Verify `<PORT>` is no longer bound (never touch `:8000`, `:5173`, or unrelated processes):
   ```bash
   lsof -nP -iTCP:<PORT> -sTCP:LISTEN
   ```
   - If any listener remains on `<PORT>`, inspect its PID and command line:
     ```bash
     ps -o pid=,command= -p <PID>
     ```
   - **Only** if the command line matches `chunk_me.main:app` / `uvicorn` on `--port <PORT>`, send `kill -TERM <PID>`, re-check `lsof -nP -iTCP:<PORT> -sTCP:LISTEN`, and escalate to `kill -KILL <PID>` only if it is still listening.
   - Re-verify `lsof -nP -iTCP:<PORT> -sTCP:LISTEN` returns empty (or fall back to a Python `socket.bind(('127.0.0.1', <PORT>))` check if `lsof` is unavailable).
   - If `<PORT>` still remains bound or cannot be verified/freed (e.g., sandbox restriction), explicitly record `<PORT>` and PID in Remaining Action Items.
4. Call `manage_task` (`Action: "list"`) to confirm zero spawned E2E daemon tasks remain running.
