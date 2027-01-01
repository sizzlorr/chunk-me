---
trigger: glob
globs: "src/chunk_me/core/**/*, src/chunk_me/db/**/*, src/chunk_me/lifespan.py, alembic/**/*, Dockerfile, docker-compose.yml, render.yaml, pyproject.toml, scripts/**/*"
description: "Backend Python 3.12+, SQLAlchemy 2.0 async, Neon Postgres, Alembic, Redis/Upstash, and Docker constraints."
---

# Backend, Database & Infrastructure Constraints

- **Modern Python 3.12+ Idioms:** Use Pydantic v2 (`BaseModel`, `ConfigDict`, `model_validator`, Discriminated Unions), `pydantic-settings` (no direct `os.environ` in app logic), SQLAlchemy 2.0 `select()`, and `uv` exclusively.
- **Static Analysis & Typing:** Zero errors on `ruff check`, `ruff format --check`, and `mypy --strict`. Isolate untyped third-party packages (`pymupdf`, `flashrank`) behind thin typed adapters with targeted `[[tool.mypy.overrides]]` only for those external modules.
- **Database Drivers & Cloud Readiness:**
  - SQLAlchemy 2.0 async API (`AsyncSession`, `select()`, `postgresql+asyncpg://`) with `pool_pre_ping=True`, `pool_recycle`, and `sslmode=require` mapped to `connect_args={"ssl": "require"}` for Neon Postgres.
  - Use `Alembic` for all schema migrations.
  - LangGraph `AsyncPostgresSaver` uses `psycopg` (`postgresql://`), derived via `Settings.checkpoint_database_url`.
  - Support both `redis://` and Upstash TLS `rediss://` URLs.
- **Document Storage & Infra:**
  - Parse PDFs (`pymupdf` / `pymupdf4llm`), `.md`, and `.txt` (~10MB max) and store normalized text & structural metadata directly in PostgreSQL. No S3/MinIO or persistent local upload dirs.
  - Keep `deepeval` in `--dev` only, gated behind `@pytest.mark.eval` so default `uv run pytest` stays fast, offline, and free of live LLM calls.
  - Keep self-hosted Langfuse in `docker-compose.yml` strictly under `--profile observability`.
