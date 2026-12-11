← [Master Plan](../PLAN.md) · [Next: M2](milestone-02-chunking-ingestion.md)

# Milestone 1: Project Skeleton, Tooling, Auth & Async FastAPI Foundation (Backend Only)

### Goal & Scope
Establish a rock-solid Python 3.12 async FastAPI foundation with strict static analysis (`ruff`, `mypy --strict`), local Docker Compose infrastructure (Postgres+pgvector, Redis, optional Langfuse), Neon/Upstash-compatible connection lifecycles, passcode-gated Bearer JWT auth, Redis sliding-window rate limiting, and a multiplexed `asyncio.TaskGroup` SSE proof-of-concept endpoint.

### Dependencies (`uv add`)
- **Runtime:**
  - `fastapi>=0.115`
  - `uvicorn[standard]>=0.32`
  - `pydantic>=2.10`
  - `pydantic-settings>=2.6`
  - `sqlalchemy[asyncio]>=2.0.36`
  - `asyncpg>=0.30`
  - `pgvector>=0.3.6`
  - `alembic>=1.14`
  - `redis>=5.2`
  - `structlog>=24.4`
  - `pyjwt>=2.10`
  - `httpx>=0.28`
- **Dev (`uv add --dev`):**
  - `ruff>=0.8`
  - `mypy>=1.13`
  - `pytest>=8.3`
  - `pytest-asyncio>=0.24`

### File Tree
```text
chunk_me/
├── .env.example
├── .gitignore                       # Exclude secrets, venvs, Python/tool caches, IDE files, Node/ONNX artifacts
├── docker-compose.yml
├── DEV_LOG.md
├── pyproject.toml                   # Update deps, scripts, ruff, mypy --strict, pytest config
├── src/
│   ├── main.py                      # DELETE unused PyCharm placeholder
│   └── chunk_me/
│       ├── __init__.py
│       ├── main.py                  # FastAPI app factory, lifespan, CORS, exception handlers
│       ├── core/
│       │   ├── __init__.py
│       │   ├── config.py            # pydantic-settings Settings (DB, Redis, Auth, Limits, Langfuse)
│       │   ├── logging.py           # structlog JSON/console setup + request_id contextvar
│       │   ├── database.py          # AsyncEngine (Neon SSL + pool_pre_ping), async_sessionmaker, get_db
│       │   ├── redis.py             # Async Redis client lifecycle + get_redis dependency
│       │   ├── security.py          # Passcode verification, HS256 Bearer JWT issue/verify, SessionUser
│       │   └── rate_limit.py        # Redis sliding-window ZSET rate limiter dependency
│       ├── schemas/
│       │   ├── __init__.py
│       │   ├── common.py            # HealthResponse, DependencyStatus, ErrorResponse
│       │   └── auth.py              # LoginRequest, TokenResponse, SessionClaims
│       └── api/
│           ├── __init__.py
│           └── v1/
│               ├── __init__.py
│               ├── router.py        # Mounts /health, /auth, /sse
│               ├── health.py        # GET /api/v1/health (checks Postgres SELECT 1 + Redis PING)
│               ├── auth.py          # POST /api/v1/auth/login, GET /api/v1/auth/me
│               └── sse_demo.py      # GET /api/v1/sse/demo (concurrent TaskGroup -> asyncio.Queue SSE)
└── tests/
    ├── __init__.py
    ├── conftest.py                  # AsyncClient ASGITransport fixture, test settings, fake/unit overrides
    └── unit/
        ├── test_config.py           # Settings validation, asyncpg->psycopg URL derivation
        ├── test_health.py           # Health endpoint ok + degraded 503 cases
        ├── test_auth.py             # Passcode check, JWT claims, expired/invalid token rejection
        ├── test_rate_limit.py       # Sliding window enforcement + 429 Retry-After
        └── test_sse_demo.py         # Multiplexed SSE emits interleaved stream_a/stream_b + done
```

### Core Modules & Contracts
1. **`core/config.py`**:
   - `Settings(BaseSettings)` with `model_config = SettingsConfigDict(env_file=".env", extra="ignore")`:
     - `app_env: Literal["development", "test", "production"] = "development"`
     - `port: int = 8000`
     - `database_url: str` (asyncpg URL; helper `sync_database_url` / `checkpoint_database_url` for psycopg & Neon SSL query params)
     - `redis_url: str` (supports `redis://` and `rediss://`)
     - `demo_passcode: str` (validated non-empty in prod)
     - `jwt_secret_key: SecretStr`, `jwt_ttl_hours: int = 24`
     - `rate_limit_requests_per_minute: int = 30`
     - `gemini_api_key: SecretStr | None = None`, `openrouter_api_key: SecretStr | None = None` (optional in M1 so tests & healthcheck run without live keys)
     - `langfuse_public_key`, `langfuse_secret_key`, `langfuse_host` (optional)
     - `cors_origins: list[str]`, `allow_iframe_embedding: bool = True`
2. **`core/database.py`**:
   - `create_async_engine_from_settings(settings)` normalizing `sslmode=require` into `asyncpg` `connect_args={"ssl": "require"}` (since `asyncpg` does not accept `sslmode` in DSN the way `psycopg` does!), with `pool_pre_ping=True`, `pool_recycle=300`.
3. **`core/security.py`**:
   - Constant-time passcode check (`hmac.compare_digest`).
   - Issues HS256 JWT containing `sub` (`session:<uuid>`), `session_id` (`uuid4`), `role` (`"demo"`), `iat`, `exp`.
   - `get_current_session` FastAPI dependency extracting `HTTPBearer` token and returning typed `SessionClaims`.
4. **`core/rate_limit.py`**:
   - Atomic Redis Lua or pipeline sliding-window counter (`ZREMRANGEBYSCORE` + `ZCARD` + `ZADD` + `EXPIRE`) keyed by `rl:{session_id}:{bucket}` returning `429 Too Many Requests` with `Retry-After` header.
5. **`api/v1/sse_demo.py`**:
   - Demonstrates the exact concurrency primitive used later in Milestone 5: `asyncio.TaskGroup` spawning two producers (`producer_a`, `producer_b`) pushing typed SSE frames onto a shared bounded `asyncio.Queue[str | None]`, drained by an `async def event_generator()` inside `StreamingResponse(..., media_type="text/event-stream")` with `Cache-Control: no-cache` and `X-Accel-Buffering: no`.
6. **`docker-compose.yml`**:
   - `postgres`: `pgvector/pgvector:pg16` on `5432` with healthcheck (`pg_isready`) and persistent volume.
   - `redis`: `redis:7-alpine` on `6379` with healthcheck (`redis-cli ping`).
   - `langfuse-*`: gated under `profiles: ["observability"]` so default `docker compose up -d` starts fast & lightweight (~250MB RAM).
7. **`.gitignore` (GitHub Push Safety)**:
   - Exclude environment & secret files (`.env`, `.env.*` while explicitly keeping `!.env.example`), virtual environments (`.venv/`), Python bytecode & tool caches (`__pycache__/`, `*.py[cod]`, `.mypy_cache/`, `.ruff_cache/`, `.pytest_cache/`, `.coverage`, `htmlcov/`), IDE & OS files (`.idea/`, `.vscode/`, `.DS_Store`), frontend build/deps (`frontend/node_modules/`, `frontend/dist/`), local model caches (`.cache/` / FlashRank ONNX weights), and log files (`*.log`).

### Verification Steps & Definition of Done
1. `docker compose up -d` -> Postgres & Redis healthy.
2. `uv run ruff check .` and `uv run ruff format --check .` -> 0 errors.
3. `uv run mypy .` -> 0 errors under strict mode.
4. `uv run pytest` -> all Milestone 1 unit tests pass.
5. Manual smoke test: start `uv run uvicorn chunk_me.main:app --reload`, verify `GET /api/v1/health` returns `200`, `POST /api/v1/auth/login` issues a JWT, and `curl -N -H "Authorization: Bearer ..." http://localhost:8000/api/v1/sse/demo` streams interleaved SSE events.
6. Append Milestone 1 entry to `DEV_LOG.md`.
