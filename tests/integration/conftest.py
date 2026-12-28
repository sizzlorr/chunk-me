"""Shared session-scoped integration test fixtures and helpers for Postgres and Redis."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool
from redis.asyncio import Redis, from_url
from sqlalchemy import delete, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from chunk_me.core.database import create_session_factory, prepare_asyncpg_engine_args
from chunk_me.db.models import Document
from chunk_me.services.embeddings import EmbeddingTaskType
from chunk_me.services.llm.base import LLMProviderError, VisionResult

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_LOCAL_DB_URL = "postgresql+asyncpg://chunkme:chunkme@localhost:5432/chunkme"
_DEFAULT_LOCAL_REDIS_URL = "redis://localhost:6379/0"


def _read_dotenv_values() -> dict[str, str]:
    dotenv_path = _REPO_ROOT / ".env"
    if not dotenv_path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in dotenv_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, raw = stripped.split("=", 1)
        values[key.strip()] = raw.strip().strip('"').strip("'")
    return values


def _guard_against_production(*, has_explicit_test_url: bool, target: str) -> None:
    if has_explicit_test_url:
        return
    dotenv_vals = _read_dotenv_values()
    app_env = (os.environ.get("APP_ENV") or dotenv_vals.get("APP_ENV") or "").strip().lower()
    if app_env == "production":
        pytest.fail(
            f"Refusing to run {target} integration tests with APP_ENV=production "
            "without an explicit TEST_DATABASE_URL / TEST_REDIS_URL."
        )


def resolve_integration_db_url() -> str:
    """Resolve Postgres asyncpg URL for integration tests with production safety guard."""
    explicit_test = (os.environ.get("TEST_DATABASE_URL") or "").strip()
    if explicit_test:
        return explicit_test
    _guard_against_production(has_explicit_test_url=False, target="Postgres")
    env_url = (os.environ.get("DATABASE_URL") or "").strip()
    if env_url:
        return env_url
    raw = _read_dotenv_values().get("DATABASE_URL", "").strip()
    if raw.startswith("postgresql+asyncpg://"):
        return raw
    return _DEFAULT_LOCAL_DB_URL


def resolve_integration_redis_url() -> str:
    """Resolve Redis URL for integration tests with production safety guard."""
    explicit_test = (os.environ.get("TEST_REDIS_URL") or "").strip()
    if explicit_test:
        return explicit_test
    _guard_against_production(has_explicit_test_url=False, target="Redis")
    env_url = (os.environ.get("REDIS_URL") or "").strip()
    if env_url:
        return env_url
    raw = _read_dotenv_values().get("REDIS_URL", "").strip()
    if raw.startswith(("redis://", "rediss://")):
        return raw
    return _DEFAULT_LOCAL_REDIS_URL


def to_psycopg_url(asyncpg_url: str) -> str:
    """Convert a SQLAlchemy asyncpg URL into a plain psycopg connection string."""
    return make_url(asyncpg_url).set(drivername="postgresql").render_as_string(hide_password=False)


def _redact_url_password(url: str) -> str:
    try:
        return make_url(url).render_as_string(hide_password=True)
    except Exception:
        return "<redacted-url>"


class Deterministic768Provider:
    """Offline 768-dim embedding provider shared across DB integration tests."""

    def __init__(
        self,
        *,
        fail_once: bool = False,
        fixed_vector: list[float] | None = None,
    ) -> None:
        self.call_count = 0
        self._fail_once = fail_once
        self._fixed_vector = fixed_vector

    @property
    def model_name(self) -> str:
        return "gemini-embedding-001"

    @property
    def dimensions(self) -> int:
        return 768

    async def embed_texts(
        self,
        texts: Sequence[str],
        *,
        task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        _ = task_type
        self.call_count += 1
        if self._fail_once and self.call_count == 1:
            raise RuntimeError("Simulated embedding outage")
        if self._fixed_vector is not None:
            return [list(self._fixed_vector) for _ in texts]
        vectors: list[list[float]] = []
        for idx, item in enumerate(texts):
            vec = [0.0] * 768
            vec[0] = float((len(item) % 97) + 1) / 100.0
            vec[1] = float((idx % 53) + 1) / 100.0
            vectors.append(vec)
        return vectors

    async def embed_query(self, query: str) -> list[float]:
        return (await self.embed_texts([query], task_type="RETRIEVAL_QUERY"))[0]


class StubVisionProvider:
    """Configurable offline Vision LLM stub for figure-indexing integration tests."""

    def __init__(
        self,
        *,
        text: str = "Pin GP0 connects directly to UART0_TX transceiver.",
        fail_bytes: bytes | None = None,
        error_message: str = "429 RESOURCE_EXHAUSTED",
    ) -> None:
        self.calls = 0
        self._text = text
        self._fail_bytes = fail_bytes
        self._error_message = error_message

    async def generate_from_image(
        self,
        *,
        image_bytes: bytes,
        media_type: str,
        prompt: str,
        system_prompt: str,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 512,
        timeout_seconds: float | None = None,
    ) -> VisionResult:
        _ = (
            media_type,
            prompt,
            system_prompt,
            temperature,
            max_tokens,
            timeout_seconds,
        )
        self.calls += 1
        if self._fail_bytes is not None and image_bytes == self._fail_bytes:
            raise LLMProviderError(self._error_message)
        return VisionResult(
            text=self._text,
            model=model or "gemini-3.5-flash-lite",
            input_tokens=120,
            output_tokens=18,
        )


def make_retrieval_snapshot(
    strategy: str,
    *,
    rerank_cost_usd: float = 0.0,
    chunks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a minimal ArenaRun retrieval snapshot dict for SQL integration tests."""
    return {
        "chunks": list(chunks or []),
        "near_miss_chunks": [],
        "telemetry": {
            "embed_ms": 2.0,
            "db_search_ms": 4.0,
            "rerank_ms": 5.0,
            "total_ms": 11.0,
            "dense_candidates": 4 if chunks is None else len(chunks),
            "sparse_candidates": 2 if chunks is None else len(chunks),
            "fused_candidates": 5 if chunks is None else len(chunks),
            "hydrated_candidates": 5 if chunks is None else len(chunks),
            "reranker_enabled": True,
            "rerank_cost_usd": rerank_cost_usd,
            "strategy": strategy,
        },
    }


def make_side_metrics(
    side: str,
    model: str,
    *,
    ttft_ms: float | None = 100.0,
    total_ms: float = 300.0,
    cost_usd: float = 0.001,
) -> dict[str, Any]:
    """Build a minimal ArenaRun side metrics dict for SQL integration tests."""
    return {
        "side": side,
        "model": model,
        "ttft_ms": ttft_ms,
        "total_ms": total_ms,
        "input_tokens": 100,
        "output_tokens": 25,
        "cost_usd": cost_usd,
        "error": None,
    }


def make_eval_payload(
    *,
    winner: str = "tie",
    faith_a: float = 1.0,
    rel_a: float = 1.0,
    faith_b: float = 1.0,
    rel_b: float = 1.0,
) -> dict[str, Any]:
    """Build a minimal ArenaRun eval_result dict for SQL integration tests."""
    check: dict[str, Any] = {
        "cited_indices": [1],
        "valid_indices": [1],
        "invalid_indices": [],
        "total_citations": 1,
        "has_citations": True,
        "syntax_accuracy": 1.0,
    }
    return {
        "side_a": {
            "faithfulness": faith_a,
            "answer_relevancy": rel_a,
            "citation_accuracy": 1.0,
            "notes": "ok",
            "citation_check": check,
            "abstained": False,
        },
        "side_b": {
            "faithfulness": faith_b,
            "answer_relevancy": rel_b,
            "citation_accuracy": 1.0,
            "notes": "ok",
            "citation_check": check,
            "abstained": False,
        },
        "winner": winner,
        "reasoning": "test",
        "judge_model": "gemini-3.5-flash-lite",
        "eval_ms": 120.0,
        "used_fallback": False,
        "rubric": "standard",
    }


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def pg_engine() -> AsyncIterator[AsyncEngine]:
    """Create a single shared AsyncEngine for the entire integration test session."""
    raw_url = resolve_integration_db_url()
    clean_url, connect_args = prepare_asyncpg_engine_args(raw_url)
    engine: AsyncEngine = create_async_engine(clean_url, connect_args=connect_args)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        await engine.dispose()
        redacted_url = _redact_url_password(clean_url)
        if os.environ.get("CI") == "true":
            pytest.fail(f"Live Postgres required in CI ({redacted_url}): {exc}")
        pytest.skip(f"Live Postgres unavailable ({redacted_url}): {exc}")

    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def pg_session_factory(
    pg_engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """Return a shared async_sessionmaker bound to the session-scoped Postgres engine."""
    return create_session_factory(pg_engine)


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def checkpoint_pool(
    pg_engine: AsyncEngine,
) -> AsyncIterator[AsyncConnectionPool[AsyncConnection[DictRow]]]:
    """Provide a shared psycopg AsyncConnectionPool with LangGraph checkpoint tables ready."""
    _ = pg_engine
    psycopg_url = to_psycopg_url(resolve_integration_db_url())
    pool: AsyncConnectionPool[AsyncConnection[DictRow]] = AsyncConnectionPool(
        conninfo=psycopg_url,
        connection_class=AsyncConnection[DictRow],
        min_size=1,
        max_size=3,
        open=False,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
    )
    await pool.open()
    try:
        saver = AsyncPostgresSaver(pool)
        await saver.setup()
        yield pool
    finally:
        await pool.close()


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def ensure_checkpoint_tables(
    checkpoint_pool: AsyncConnectionPool[AsyncConnection[DictRow]],
) -> None:
    """Guarantee LangGraph Postgres checkpoint tables exist regardless of test order."""
    _ = checkpoint_pool


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def live_redis() -> AsyncIterator[Redis]:
    """Yield a single shared async Redis client for the integration test session."""
    redis_url = resolve_integration_redis_url()
    client = from_url(redis_url, decode_responses=False)
    try:
        await client.ping()
    except Exception as exc:
        await client.aclose()
        redacted_url = _redact_url_password(redis_url)
        if os.environ.get("CI") == "true":
            pytest.fail(f"Live Redis required in CI ({redacted_url}): {exc}")
        pytest.skip(f"Live Redis unavailable at {redacted_url}: {exc}")

    try:
        yield client
    finally:
        await client.aclose()


@pytest_asyncio.fixture(loop_scope="session")
async def track_document_cleanup(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[list[UUID]]:
    """Track Document UUIDs created by a test and delete them on teardown."""
    tracked_ids: list[UUID] = []
    try:
        yield tracked_ids
    finally:
        if tracked_ids:
            async with pg_session_factory() as session:
                await session.execute(delete(Document).where(Document.id.in_(tracked_ids)))
                await session.commit()
