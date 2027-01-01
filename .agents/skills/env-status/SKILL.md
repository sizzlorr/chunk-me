---
name: env-status
description: >-
  Invoke only when explicitly requested by the user. Answers "What is the
  current state of the system?" for chunk_me by running a read-only, secret-safe
  inspection of git branches and worktrees, local service ports, Alembic
  migration state, redacted environment keys, local toolchain, and optional
  GitHub PR/CI status.
---

# Environment Status (`chunk_me`)

Provides a fast, read-only snapshot of the `chunk_me` workspace, local services, database migrations, configuration readiness, and optional GitHub PR/CI state.

---

## Steps

1. Run the read-only status script from the repository (or worktree) root:
   ```bash
   uv run python .agents/skills/env-status/scripts/env_status.py
   ```
   - Pass `--no-remote` for strictly offline/local checks (skips `gh` PR/CI queries).
   - Pass `--json` if structured JSON output is needed.

2. Review the output carefully. The script strictly redacts `.env` values (`SET` / `EMPTY` / `MISSING` only) and prints sanitized non-secret runtime targets (`APP_ENV`, credential-stripped DB/Redis scheme & host, cleanup interval) — never secrets.

3. Summarize the current state concisely for the user, highlighting:
   - **Git & Worktrees:** active branch, working tree cleanliness, ahead/behind vs `origin/main` & `staging`, active worktrees, and any in-flight `docs/features/` specs.
   - **Local Services & Ports:** whether FastAPI (`8000`/`8080`), Vite (`5173`), Postgres (`5432`), Redis (`6379`), and Langfuse (`3000`) are listening, plus running Docker containers if Docker is available.
   - **Migrations:** repo Alembic head revision(s) vs live DB `alembic current` status (when Postgres is reachable).
   - **Config & Toolchain Readiness:** any `MISSING` or `EMPTY` required keys in `.env`, sanitized runtime targets (`APP_ENV`, credential-stripped DB/Redis host & scheme), missing `.venv` / `frontend/node_modules` / `.cache/flashrank`, and available CLI tools (`uv`, `npm`, `gh`, `docker`, `gcloud`).
   - **Remote GitHub State (if available):** open PRs and latest CI workflow conclusions, or note if `gh` is not installed/authenticated.
   - **Recommended Next Action:** e.g., start Postgres/Redis with `docker compose up -d`, continue on the active feature branch, or run `review` / `ship`.
