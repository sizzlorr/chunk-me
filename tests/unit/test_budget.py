"""Unit tests for Redis daily global AI budget tracking and HTTP circuit-breaker."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import cast
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis

from chunk_me.api.v1.arena import get_arena_service
from chunk_me.api.v1.documents import get_profiler_agent
from chunk_me.core.budget import DailyBudgetTracker
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.security import create_access_token
from tests.conftest import FakeRedis


async def test_daily_budget_tracker_accumulates_sets_ttl_and_blocks_at_cap(
    fake_redis: FakeRedis,
) -> None:
    tracker = DailyBudgetTracker(cast(Redis, fake_redis), daily_cap_usd=0.05)
    fixed_now = datetime(2026, 12, 11, 14, 30, tzinfo=UTC)
    expected_key = "budget:daily:2026-12-11"

    initial = await tracker.get_status(now=fixed_now)
    assert initial.allowed is True
    assert initial.spent_usd == 0.0
    assert initial.remaining_usd == pytest.approx(0.05)

    total = await tracker.record_spend(0.02, now=fixed_now)
    assert total == pytest.approx(0.02)
    assert fake_redis.kv_ttls[expected_key] == 60 * 60 * 48

    mid = await tracker.get_status(now=fixed_now)
    assert mid.allowed is True
    assert mid.spent_usd == pytest.approx(0.02)
    assert mid.remaining_usd == pytest.approx(0.03)

    await tracker.record_spend(0.03, now=fixed_now)
    capped = await tracker.get_status(now=fixed_now)
    assert capped.allowed is False
    assert capped.spent_usd == pytest.approx(0.05)
    assert capped.remaining_usd == 0.0


async def test_daily_budget_tracker_zero_cap_and_redis_failure_fail_open(
    fake_redis: FakeRedis,
) -> None:
    unlimited = DailyBudgetTracker(cast(Redis, fake_redis), daily_cap_usd=0.0)
    await unlimited.record_spend(10.0)
    status_unlimited = await unlimited.get_status()
    assert status_unlimited.allowed is True

    fake_redis.healthy = False
    resilient = DailyBudgetTracker(cast(Redis, fake_redis), daily_cap_usd=1.0)
    assert await resilient.record_spend(0.5) == 0.0
    status_outage = await resilient.get_status()
    assert status_outage.allowed is True


async def test_budget_circuit_breaker_blocks_arena_and_upload_with_503(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
    fake_redis: FakeRedis,
) -> None:
    async def _fake_db() -> AsyncIterator[object]:
        yield object()

    test_app.dependency_overrides[get_db_session] = _fake_db
    test_app.dependency_overrides[get_arena_service] = lambda: object()
    test_app.dependency_overrides[get_profiler_agent] = lambda: object()

    tracker = DailyBudgetTracker(
        cast(Redis, fake_redis),
        daily_cap_usd=test_settings.daily_budget_usd_cap,
    )
    test_app.state.budget_tracker = tracker
    await tracker.record_spend(test_settings.daily_budget_usd_cap)

    token, _ = create_access_token(role="demo", session_id="sess-budget", settings=test_settings)
    headers = {"Authorization": f"Bearer {token}"}

    arena_resp = await async_client.post(
        "/api/v1/arena/stream",
        headers=headers,
        json={
            "mode": "model_comparison",
            "document_id": str(uuid4()),
            "index_a_id": str(uuid4()),
            "model_a": "gemini-3.5-flash-lite",
            "model_b": "gemini-3.5-flash",
            "query": "Test budget block",
        },
    )
    assert arena_resp.status_code == 503
    assert "Retry-After" in arena_resp.headers
    assert arena_resp.headers["X-Budget-Cap-USD"] == f"{test_settings.daily_budget_usd_cap:.4f}"
    assert "budget cap" in arena_resp.json()["detail"].lower()

    upload_resp = await async_client.post(
        "/api/v1/documents/upload",
        headers=headers,
        files={"file": ("notes.md", b"# Hello", "text/markdown")},
    )
    assert upload_resp.status_code == 503

    health_resp = await async_client.get("/api/v1/health")
    assert health_resp.status_code == 200
