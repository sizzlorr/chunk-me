"""Redis sliding-window rate limiter using an atomic Lua script."""

import inspect
import ipaddress
import math
import time
from collections import deque
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from fastapi import Depends, HTTPException, Request, status
from redis.asyncio import Redis
from redis.exceptions import RedisError

from chunk_me.core.config import Settings
from chunk_me.core.logging import get_logger
from chunk_me.core.redis import get_redis
from chunk_me.core.security import get_app_settings, get_current_session
from chunk_me.schemas.auth import SessionClaims

_logger = get_logger(__name__)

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


class InMemorySlidingWindowRateLimiter:
    """Bounded in-memory sliding-window fallback used when Redis is unavailable."""

    def __init__(self, *, max_keys: int = 4096) -> None:
        self._max_keys = max(1, max_keys)
        self._windows: dict[str, deque[int]] = {}

    def check(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
    ) -> RateLimitResult:
        """Record an attempt in process memory when Redis degrades on non-LLM routes."""
        now_ms = int(time.time() * 1000)
        window_ms = window_seconds * 1000
        cutoff = now_ms - window_ms

        bucket = self._windows.get(key)
        if bucket is None:
            if len(self._windows) >= self._max_keys:
                self._windows.pop(next(iter(self._windows)))
            bucket = deque()
            self._windows[key] = bucket

        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= limit:
            retry_ms = max(1, math.ceil(bucket[0] + window_ms - now_ms)) if bucket else window_ms
            return RateLimitResult(
                allowed=False,
                limit=limit,
                remaining=0,
                retry_after_seconds=math.ceil(retry_ms / 1000),
            )

        bucket.append(now_ms)
        return RateLimitResult(
            allowed=True,
            limit=limit,
            remaining=max(0, limit - len(bucket)),
            retry_after_seconds=0,
        )


def is_trusted_proxy(host: str, trusted_cidrs: Sequence[str]) -> bool:
    """Return True if ``host`` matches any configured trusted proxy CIDR or ``*``."""
    if not host or not trusted_cidrs:
        return False
    if "*" in trusted_cidrs:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    for cidr in trusted_cidrs:
        try:
            if ip in ipaddress.ip_network(cidr, strict=False):
                return True
        except ValueError:
            continue
    return False


_is_trusted_proxy = is_trusted_proxy


def _client_ip_from_request(
    request: Request,
    trusted_proxy_cidrs: Sequence[str] = (),
) -> str:
    """Extract client IP, trusting ``X-Forwarded-For`` only from configured proxy CIDRs."""
    peer_host = request.client.host if (request.client is not None and request.client.host) else ""
    if is_trusted_proxy(peer_host, trusted_proxy_cidrs):
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
            for hop in reversed(hops):
                if not is_trusted_proxy(hop, trusted_proxy_cidrs):
                    return hop
            if hops:
                return hops[0]
    return peer_host or "unknown"


def _get_fallback_limiter(request: Request) -> InMemorySlidingWindowRateLimiter:
    limiter = getattr(request.app.state, "fallback_rate_limiter", None)
    if not isinstance(limiter, InMemorySlidingWindowRateLimiter):
        limiter = InMemorySlidingWindowRateLimiter()
        request.app.state.fallback_rate_limiter = limiter
    return limiter


async def _enforce_rate_limit(
    *,
    redis_client: Redis,
    request: Request,
    key: str,
    limit: int,
    window_seconds: int,
    fail_closed: bool = False,
) -> None:
    """Execute rate-limit check, degrading to memory or failing closed on Redis outages."""
    limiter = SlidingWindowRateLimiter(redis_client)
    degraded = False
    try:
        result = await limiter.check(key, limit=limit, window_seconds=window_seconds)
    except (RedisError, ConnectionError, TimeoutError, OSError) as exc:
        _logger.warning(
            "rate_limit_redis_unavailable",
            key=key,
            fail_closed=fail_closed,
            error=str(exc),
        )
        if fail_closed:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Rate-limiting service temporarily unavailable. Please retry shortly.",
                headers={"Retry-After": "5"},
            ) from exc
        degraded = True
        result = _get_fallback_limiter(request).check(
            key,
            limit=limit,
            window_seconds=window_seconds,
        )

    rate_headers = {
        "X-RateLimit-Limit": str(result.limit),
        "X-RateLimit-Remaining": str(result.remaining),
    }
    if degraded:
        rate_headers["X-RateLimit-Degraded"] = "memory"
    request.state.rate_limit_headers = rate_headers

    if not result.allowed:
        error_headers = {
            "Retry-After": str(result.retry_after_seconds),
            **rate_headers,
            "X-RateLimit-Remaining": "0",
        }
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please retry later.",
            headers=error_headers,
        )


def require_session_rate_limit(
    bucket: str,
    *,
    limit: int | None = None,
    window_seconds: int | None = None,
    fail_closed: bool = False,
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
            fail_closed=fail_closed,
        )

    return dependency


def require_ip_rate_limit(
    bucket: str,
    *,
    limit: int | None = None,
    window_seconds: int | None = None,
    fail_closed: bool = False,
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
        client_ip = _client_ip_from_request(
            request,
            trusted_proxy_cidrs=settings.trusted_proxy_cidrs,
        )
        key = f"rl:{bucket}:ip:{client_ip}"
        await _enforce_rate_limit(
            redis_client=redis_client,
            request=request,
            key=key,
            limit=effective_limit,
            window_seconds=effective_window,
            fail_closed=fail_closed,
        )

    return dependency
