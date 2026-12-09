"""Redis sliding-window rate limiter using an atomic Lua script."""

import inspect
import math
import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from fastapi import Depends, HTTPException, Request, status
from redis.asyncio import Redis

from chunk_me.core.config import Settings
from chunk_me.core.redis import get_redis
from chunk_me.core.security import get_app_settings, get_current_session
from chunk_me.schemas.auth import SessionClaims

# Atomic ZSET sliding window: removes expired entries, checks count, inserts current
# timestamp member when allowed, or computes exact retry-after ms from oldest entry.
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now_ms = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

local cutoff = now_ms - window_ms
redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)

local count = redis.call('ZCARD', key)
if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_ms = window_ms
    if oldest[2] ~= nil then
        retry_ms = math.max(1, math.ceil(tonumber(oldest[2]) + window_ms - now_ms))
    end
    return {0, count, retry_ms}
end

redis.call('ZADD', key, now_ms, member)
redis.call('PEXPIRE', key, window_ms)
return {1, count + 1, 0}
"""


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    """Outcome of a single sliding-window rate-limit check."""

    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


class SlidingWindowRateLimiter:
    """Sliding-window rate limiter backed by a Redis sorted set."""

    def __init__(self, redis_client: Redis) -> None:
        self._redis = redis_client

    async def check(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
    ) -> RateLimitResult:
        """Record an attempt against ``key`` if under ``limit`` within ``window_seconds``."""
        now_ms = int(time.time() * 1000)
        window_ms = window_seconds * 1000
        member = f"{now_ms}:{uuid4().hex}"

        raw_call = self._redis.eval(
            _SLIDING_WINDOW_LUA,
            1,
            key,
            str(now_ms),
            str(window_ms),
            str(limit),
            member,
        )
        raw: Any = await raw_call if inspect.isawaitable(raw_call) else raw_call
        if not isinstance(raw, list | tuple) or len(raw) < 3:
            raise RuntimeError("Unexpected Redis rate-limiter Lua return value")

        allowed_int = int(raw[0])
        count = int(raw[1])
        retry_ms = int(raw[2])

        allowed = allowed_int == 1
        remaining = max(0, limit - count)
        retry_after_seconds = math.ceil(retry_ms / 1000) if not allowed else 0
        return RateLimitResult(
            allowed=allowed,
            limit=limit,
            remaining=remaining,
            retry_after_seconds=retry_after_seconds,
        )


def _client_ip_from_request(request: Request) -> str:
    """Extract client IP respecting X-Forwarded-For behind reverse proxies."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first_hop = forwarded.split(",")[0].strip()
        if first_hop:
            return first_hop
    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"


async def _enforce_rate_limit(
    *,
    redis_client: Redis,
    request: Request,
    key: str,
    limit: int,
    window_seconds: int,
) -> None:
    """Execute rate-limit check, record response headers on request.state, or raise HTTP 429."""
    limiter = SlidingWindowRateLimiter(redis_client)
    result = await limiter.check(key, limit=limit, window_seconds=window_seconds)
    request.state.rate_limit_headers = {
        "X-RateLimit-Limit": str(result.limit),
        "X-RateLimit-Remaining": str(result.remaining),
    }

    if not result.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please retry later.",
            headers={
                "Retry-After": str(result.retry_after_seconds),
                "X-RateLimit-Limit": str(result.limit),
                "X-RateLimit-Remaining": "0",
            },
        )


def require_session_rate_limit(
    bucket: str,
    *,
    limit: int | None = None,
    window_seconds: int | None = None,
) -> Callable[..., Coroutine[Any, Any, None]]:
    """Return a FastAPI dependency enforcing per-session sliding-window rate limits."""

    async def dependency(
        request: Request,
        session: SessionClaims = Depends(get_current_session),
        redis_client: Redis = Depends(get_redis),
        settings: Settings = Depends(get_app_settings),
    ) -> None:
        effective_limit = limit if limit is not None else settings.rate_limit_requests_per_minute
        effective_window = (
            window_seconds if window_seconds is not None else settings.rate_limit_window_seconds
        )
        key = f"rl:{bucket}:session:{session.session_id}"
        await _enforce_rate_limit(
            redis_client=redis_client,
            request=request,
            key=key,
            limit=effective_limit,
            window_seconds=effective_window,
        )

    return dependency


def require_ip_rate_limit(
    bucket: str,
    *,
    limit: int | None = None,
    window_seconds: int | None = None,
) -> Callable[..., Coroutine[Any, Any, None]]:
    """Return a FastAPI dependency enforcing per-IP rate limits (e.g., /auth/login)."""

    async def dependency(
        request: Request,
        redis_client: Redis = Depends(get_redis),
        settings: Settings = Depends(get_app_settings),
    ) -> None:
        effective_limit = limit if limit is not None else settings.rate_limit_requests_per_minute
        effective_window = (
            window_seconds if window_seconds is not None else settings.rate_limit_window_seconds
        )
        client_ip = _client_ip_from_request(request)
        key = f"rl:{bucket}:ip:{client_ip}"
        await _enforce_rate_limit(
            redis_client=redis_client,
            request=request,
            key=key,
            limit=effective_limit,
            window_seconds=effective_window,
        )

    return dependency
