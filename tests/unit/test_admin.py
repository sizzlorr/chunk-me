"""Unit tests for lazy ASGI factory mode (IMP-12) and admin usage telemetry (IMP-14)."""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import cast

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

import chunk_me.main as main_module
from chunk_me.core.budget import DailyBudgetTracker
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.security import create_access_token
from tests.conftest import FakeRedis


def test_main_module_uses_lazy_factory_without_eager_app() -> None:
    """chunk_me.main exposes create_app factory without instantiating app at import time."""
    assert not hasattr(main_module, "app")
    assert callable(main_module.create_app)


async def test_admin_usage_enforces_auth_and_returns_budget_and_db_counts(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
    fake_redis: FakeRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /api/v1/admin/usage requires admin role and reports Redis budget + DB counts."""
    unauth = await async_client.get("/api/v1/admin/usage")
    assert unauth.status_code == 401

    demo_token, _ = create_access_token(test_settings, role="demo", session_id="sess-demo-adm")
    forbidden = await async_client.get(
        "/api/v1/admin/usage",
        headers={"Authorization": f"Bearer {demo_token}"},
    )
    assert forbidden.status_code == 403

    tracker = DailyBudgetTracker(
        cast(Redis, fake_redis),
        daily_cap_usd=test_settings.daily_budget_usd_cap,
    )
    await tracker.record_spend(1.25)
    test_app.state.budget_tracker = tracker

    async def _fake_db() -> AsyncIterator[AsyncSession]:
        yield object()  # type: ignore[misc]

    async def _fake_stats(_db: AsyncSession, *, now: datetime) -> tuple[int, int, int, int]:
        assert now.tzinfo is not None
        return (4, 2, 3, 19)

    monkeypatch.setattr("chunk_me.api.v1.admin._query_admin_db_stats", _fake_stats)
    test_app.dependency_overrides[get_db_session] = _fake_db
    try:
        admin_token, _ = create_access_token(
            test_settings,
            role="admin",
            session_id="sess-admin-1",
        )
        resp = await async_client.get(
            "/api/v1/admin/usage",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["budget"]["allowed"] is True
        assert body["budget"]["spent_usd"] == pytest.approx(1.25)
        assert body["budget"]["cap_usd"] == pytest.approx(test_settings.daily_budget_usd_cap)
        assert body["budget"]["remaining_usd"] == pytest.approx(
            test_settings.daily_budget_usd_cap - 1.25
        )
        assert body["active_session_documents"] == 4
        assert body["active_sessions"] == 2
        assert body["demo_documents"] == 3
        assert body["total_arena_runs"] == 19
        assert "generated_at" in body
    finally:
        test_app.dependency_overrides.clear()
