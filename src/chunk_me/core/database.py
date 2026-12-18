"""Async SQLAlchemy engine lifecycle and Neon-compatible SSL handling."""

import asyncio
import ssl
import time
from collections.abc import AsyncIterator
from typing import cast

from fastapi import Request
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import text
from sqlalchemy.engine.url import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from chunk_me.core.config import Settings
from chunk_me.core.logging import get_logger
from chunk_me.schemas.common import DependencyStatus

_logger = get_logger(__name__)

_SSL_REQUIRED_MODES = frozenset({"require", "verify-ca", "verify-full"})


def prepare_asyncpg_engine_args(database_url: str) -> tuple[str, dict[str, object]]:
    """Translate libpq-style query params into asyncpg-compatible ``connect_args``.

    Neon Postgres URLs include ``?sslmode=require`` (and sometimes
    ``channel_binding=require``), which ``asyncpg`` does not accept directly in the
    DSN query string. Stripping those keys and mapping ``sslmode`` to
    ``connect_args={"ssl": "require"}`` lets the same DSN work locally and on Neon.
    """
    parsed = make_url(database_url)
    query = dict(parsed.query)
    connect_args: dict[str, object] = {}

    query.pop("channel_binding", None)
    sslmode = query.pop("sslmode", None)
    if isinstance(sslmode, str):
        normalized_sslmode = sslmode.lower()
        if normalized_sslmode == "verify-full":
            connect_args["ssl"] = ssl.create_default_context()
        elif normalized_sslmode == "verify-ca":
            ssl_ctx = ssl.create_default_context()
            ssl_ctx.check_hostname = False
            connect_args["ssl"] = ssl_ctx
        elif normalized_sslmode in _SSL_REQUIRED_MODES:
            connect_args["ssl"] = "require"

    clean_url = parsed.set(query=query).render_as_string(hide_password=False)
    return clean_url, connect_args


def create_db_engine(settings: Settings) -> AsyncEngine:
    """Create the async SQLAlchemy engine configured for serverless resilience."""
    clean_url, connect_args = prepare_asyncpg_engine_args(settings.database_url.get_secret_value())
    return create_async_engine(
        clean_url,
        echo=settings.debug,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_recycle=settings.db_pool_recycle_seconds,
        connect_args=connect_args,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create an async session factory bound to the application's engine."""
    return async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


def create_checkpoint_pool(
    settings: Settings,
) -> AsyncConnectionPool[AsyncConnection[DictRow]]:
    """Create a Neon-resilient psycopg connection pool for LangGraph ``AsyncPostgresSaver``.

    Enables ``AsyncConnectionPool.check_connection`` pre-ping, TCP keepalives,
    ``min_size=0``, and bounded ``max_idle`` / ``max_lifetime`` so connections closed
    by Neon's ~5-minute scale-to-zero suspend are evicted before lending.
    """
    max_lifetime = float(settings.db_pool_recycle_seconds)
    max_idle = min(180.0, max_lifetime)
    return AsyncConnectionPool(
        conninfo=settings.checkpoint_database_url,
        connection_class=AsyncConnection[DictRow],
        min_size=0,
        max_size=5,
        open=False,
        check=AsyncConnectionPool.check_connection,
        max_lifetime=max_lifetime,
        max_idle=max_idle,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 3,
        },
    )


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield a scoped AsyncSession per request."""
    session_factory = cast(
        async_sessionmaker[AsyncSession],
        request.app.state.db_session_factory,
    )
    async with session_factory() as session:
        yield session


async def check_database_health(
    engine: AsyncEngine,
    timeout_seconds: float = 3.0,
    *,
    sanitize_errors: bool = False,
) -> DependencyStatus:
    """Execute ``SELECT 1`` with a bounded timeout to verify Postgres connectivity."""
    started = time.perf_counter()
    try:
        async with asyncio.timeout(timeout_seconds), engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        detail = f"{type(exc).__name__}: {exc}"
        if sanitize_errors:
            _logger.warning("health_check_database_failed", error=detail)
            detail = "Database unavailable"
        return DependencyStatus(
            status="error",
            latency_ms=elapsed_ms,
            detail=detail,
        )

    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    return DependencyStatus(status="ok", latency_ms=elapsed_ms)
