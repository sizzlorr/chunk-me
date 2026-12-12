"""Live Redis integration tests for Lua sliding-window rate limiting and budget pre-holds."""

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import pytest
from redis.asyncio import Redis, from_url

from chunk_me.core.budget import DailyBudgetTracker
from chunk_me.core.rate_limit import SlidingWindowRateLimiter

_DEFAULT_LOCAL_REDIS_URL = "redis://localhost:6379/0"


def _resolve_integration_redis_url() -> str:
    env_url = os.environ.get("TEST_REDIS_URL") or os.environ.get("REDIS_URL")
    if env_url:
        return env_url
    dotenv_path = Path(".env")
    if dotenv_path.is_file():
        for line in dotenv_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("REDIS_URL="):
                raw = stripped.split("=", 1)[1].strip().strip('"').strip("'")
                if raw.startswith(("redis://", "rediss://")):
                    return raw
    return _DEFAULT_LOCAL_REDIS_URL


@pytest.fixture
async def live_redis() -> AsyncIterator[Redis]:
    """Yield a live async Redis client, skipping locally when Redis is unavailable."""
    redis_url = _resolve_integration_redis_url()
    client = from_url(redis_url, decode_responses=False)
    try:
        await client.ping()
    except Exception as exc:
        await client.aclose()
        if os.environ.get("CI") == "true":
            pytest.fail(f"Live Redis required in CI ({redis_url}): {exc}")
        pytest.skip(f"Live Redis unavailable at {redis_url}: {exc}")

    try:
        yield client
    finally:
        await client.aclose()


async def test_live_redis_sliding_window_lua_enforces_and_expires(live_redis: Redis) -> None:
    """Verify _SLIDING_WINDOW_LUA atomic counts, PTTL, 429 retry_after, and window expiry."""
    key = f"test:rl:{uuid4().hex}"
    limiter = SlidingWindowRateLimiter(live_redis)

    try:
        first = await limiter.check(key, limit=2, window_seconds=2)
        assert first.allowed is True
        assert first.remaining == 1

        second = await limiter.check(key, limit=2, window_seconds=2)
        assert second.allowed is True
        assert second.remaining == 0

        pttl = await live_redis.pttl(key)
        assert pttl > 0

        blocked = await limiter.check(key, limit=2, window_seconds=2)
        assert blocked.allowed is False
        assert blocked.remaining == 0
        assert blocked.retry_after_seconds >= 1

        await asyncio.sleep(2.1)
        recovered = await limiter.check(key, limit=2, window_seconds=2)
        assert recovered.allowed is True
        assert recovered.remaining == 1
    finally:
        await live_redis.delete(key)


class _ScopedBudgetTracker(DailyBudgetTracker):
    """Test-only tracker scoping keys under a unique prefix while running real Lua scripts."""

    def __init__(self, redis_client: Redis, *, daily_cap_usd: float, prefix: str) -> None:
        super().__init__(redis_client, daily_cap_usd=daily_cap_usd)
        self._prefix = prefix

    def key_for_date(self, date_utc: str | None = None) -> str:
        return f"{self._prefix}:{date_utc or 'today'}"


async def test_live_redis_budget_reserve_and_reconcile_lua_atomicity(live_redis: Redis) -> None:
    """Verify _RESERVE_BUDGET_LUA & _RECONCILE_BUDGET_LUA under concurrent reservations."""
    prefix = f"test:budget:{uuid4().hex}"
    tracker = _ScopedBudgetTracker(live_redis, daily_cap_usd=0.10, prefix=prefix)
    key = tracker.key_for_date("2026-12-12")

    try:
        from datetime import UTC, datetime

        fixed_now = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
        # Launch 5 concurrent reservations of $0.04 against a $0.10 cap.
        # At most 3 can start (0.04 -> 0.08 -> 0.12 >= 0.10) before the rest are rejected.
        reservations = await asyncio.gather(
            *[tracker.reserve(0.04, now=fixed_now) for _ in range(5)]
        )
        allowed = [res for res in reservations if res.allowed]
        rejected = [res for res in reservations if not res.allowed]

        assert len(allowed) == 3
        assert len(rejected) == 2

        ttl = await live_redis.ttl(key)
        assert ttl > 0

        # Settle two to lower actual cost ($0.01 each) and one failure ($0.00).
        await tracker.reconcile(allowed[0], actual_usd=0.01)
        await tracker.reconcile(allowed[1], actual_usd=0.01)
        final_spend = await tracker.reconcile(allowed[2], actual_usd=0.0)
        assert final_spend == pytest.approx(0.02)

        status_after = await tracker.get_status(now=fixed_now)
        assert status_after.allowed is True
        assert status_after.spent_usd == pytest.approx(0.02)
        assert status_after.remaining_usd == pytest.approx(0.08)

        # Over-releasing clamps cleanly at 0.0 rather than going negative.
        clamped = await tracker.reconcile(allowed[0], actual_usd=0.0)
        assert clamped >= 0.0
    finally:
        await live_redis.delete(key)
