"""Async Redis client lifecycle supporting local redis:// and Upstash rediss://."""

import asyncio
import inspect
import time
from typing import cast

import redis.asyncio as redis_async
from fastapi import Request
from redis.asyncio import Redis

from chunk_me.core.config import Settings
from chunk_me.core.logging import get_logger
from chunk_me.schemas.common import DependencyStatus

_logger = get_logger(__name__)


def create_redis_client(settings: Settings) -> Redis:
    """Build an async Redis client configured for local or Upstash TLS URLs."""
    return redis_async.from_url(
        settings.redis_url.get_secret_value(),
        encoding="utf-8",
        decode_responses=True,
        socket_connect_timeout=5.0,
        socket_timeout=5.0,
        health_check_interval=30,
    )


def get_redis(request: Request) -> Redis:
    """Retrieve the shared async Redis client from FastAPI application state."""
    return cast(Redis, request.app.state.redis_client)


async def check_redis_health(
    redis_client: Redis,
    timeout_seconds: float = 3.0,
    *,
    sanitize_errors: bool = False,
) -> DependencyStatus:
    """Execute ``PING`` with a bounded timeout to verify Redis connectivity."""
    started = time.perf_counter()
    try:
        async with asyncio.timeout(timeout_seconds):
            ping_call = redis_client.ping()
            pong = bool(await ping_call if inspect.isawaitable(ping_call) else ping_call)
            if not pong:
                raise RuntimeError("Redis PING returned falsy response")
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        detail = f"{type(exc).__name__}: {exc}"
        if sanitize_errors:
            _logger.warning("health_check_redis_failed", error=detail)
            detail = "Redis unavailable"
        return DependencyStatus(
            status="error",
            latency_ms=elapsed_ms,
            detail=detail,
        )

    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    return DependencyStatus(status="ok", latency_ms=elapsed_ms)
