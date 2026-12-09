"""Unit tests for the Redis sliding-window rate limiter."""

import pytest
from httpx import ASGITransport, AsyncClient

from chunk_me.core.config import Settings
from chunk_me.core.security import create_access_token
from chunk_me.main import create_app
from tests.conftest import FakeAsyncEngine, FakeRedis


async def test_session_rate_limit_enforces_429_and_recovers_after_window(
    monkeypatch: pytest.MonkeyPatch,
    test_settings: Settings,
    fake_redis: FakeRedis,
    fake_db_engine: FakeAsyncEngine,
) -> None:
    strict_settings = test_settings.model_copy(
        update={
            "rate_limit_requests_per_minute": 2,
            "rate_limit_window_seconds": 60,
        }
    )
    app = create_app(strict_settings)
    app.state.redis_client = fake_redis
    app.state.db_engine = fake_db_engine

    current_time = 1_700_000_000.0
    monkeypatch.setattr("chunk_me.core.rate_limit.time.time", lambda: current_time)

    token, _ = create_access_token(strict_settings, role="demo", session_id="rl-test-session")
    headers = {"Authorization": f"Bearer {token}"}

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        first = await client.get("/api/v1/sse/demo?chunks=1&delay_ms=0", headers=headers)
        assert first.status_code == 200
        assert first.headers["X-RateLimit-Limit"] == "2"
        assert first.headers["X-RateLimit-Remaining"] == "1"

        second = await client.get("/api/v1/sse/demo?chunks=1&delay_ms=0", headers=headers)
        assert second.status_code == 200
        assert second.headers["X-RateLimit-Remaining"] == "0"

        blocked = await client.get("/api/v1/sse/demo?chunks=1&delay_ms=0", headers=headers)
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) >= 1

        # Advance fake clock past the 60s sliding window -> quota resets.
        current_time += 61.0
        recovered = await client.get("/api/v1/sse/demo?chunks=1&delay_ms=0", headers=headers)
        assert recovered.status_code == 200
