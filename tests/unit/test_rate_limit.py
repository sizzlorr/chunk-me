"""Unit tests for the Redis sliding-window rate limiter."""

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI
from httpx import AsyncClient
from starlette.requests import Request

from chunk_me.core.rate_limit import (
    InMemorySlidingWindowRateLimiter,
    _client_ip_from_request,
    require_session_rate_limit,
)
from tests.conftest import FakeAsyncSession, FakeRedis


def _mount_test_rl_route(app: FastAPI) -> None:
    @app.get(
        "/api/v1/_test/rl",
        dependencies=[Depends(require_session_rate_limit("test_rl"))],
    )
    async def _test_rl() -> dict[str, bool]:
        return {"ok": True}


async def test_session_rate_limit_enforces_429_and_recovers_after_window(
    monkeypatch: pytest.MonkeyPatch,
    make_client: Callable[..., Any],
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    current_time = 1_700_000_000.0
    monkeypatch.setattr("chunk_me.core.rate_limit.time.time", lambda: current_time)
    headers = auth_headers(role="demo", session_id="rl-test-session")

    async with make_client(
        settings_overrides={"rate_limit_requests_per_minute": 2, "rate_limit_window_seconds": 60}
    ) as (app, client):
        _mount_test_rl_route(app)

        first = await client.get("/api/v1/_test/rl", headers=headers)
        assert first.status_code == 200
        assert first.headers["X-RateLimit-Limit"] == "2"
        assert first.headers["X-RateLimit-Remaining"] == "1"

        second = await client.get("/api/v1/_test/rl", headers=headers)
        assert second.status_code == 200
        assert second.headers["X-RateLimit-Remaining"] == "0"

        blocked = await client.get("/api/v1/_test/rl", headers=headers)
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) >= 1

        # Advance fake clock past the 60s sliding window -> quota resets.
        current_time += 61.0
        recovered = await client.get("/api/v1/_test/rl", headers=headers)
        assert recovered.status_code == 200


def _make_request(*, client_host: str, forwarded_for: str | None = None) -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if forwarded_for is not None:
        headers.append((b"x-forwarded-for", forwarded_for.encode("latin-1")))
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/login",
        "headers": headers,
        "client": (client_host, 12345),
    }
    return Request(scope)


def test_client_ip_from_request_validates_trusted_proxy_cidrs() -> None:
    trusted = ["127.0.0.1/32", "10.0.0.0/8"]

    # Untrusted peer cannot spoof X-Forwarded-For.
    untrusted_req = _make_request(
        client_host="203.0.113.99",
        forwarded_for="198.51.100.1, 10.0.0.5",
    )
    assert _client_ip_from_request(untrusted_req, trusted) == "203.0.113.99"

    # Trusted proxy walks right-to-left to ignore client-prepended spoofed leftmost IP.
    trusted_req = _make_request(
        client_host="10.0.0.12",
        forwarded_for="1.2.3.4, 198.51.100.77, 10.1.2.3",
    )
    assert _client_ip_from_request(trusted_req, trusted) == "198.51.100.77"


async def test_ip_rate_limit_ignores_spoofed_xff_from_untrusted_peer(
    test_app: FastAPI,
    make_client: Callable[..., Any],
) -> None:
    # Route /api/v1/auth/login enforces limit=6 per 60s per client IP.
    async with make_client(app=test_app, client_addr=("203.0.113.50", 4321)) as (_, client):
        for idx in range(6):
            resp = await client.post(
                "/api/v1/auth/login",
                json={"passcode": "test-demo-passcode"},
                headers={"X-Forwarded-For": f"198.51.100.{idx + 1}"},
            )
            assert resp.status_code == 200

        blocked = await client.post(
            "/api/v1/auth/login",
            json={"passcode": "test-demo-passcode"},
            headers={"X-Forwarded-For": "198.51.100.250"},
        )
        assert blocked.status_code == 429


async def test_rate_limit_redis_outage_degrades_lightweight_and_fails_closed_on_expensive(
    monkeypatch: pytest.MonkeyPatch,
    make_client: Callable[..., Any],
    auth_headers: Callable[..., dict[str, str]],
    fake_redis: FakeRedis,
) -> None:
    fake_redis.healthy = False
    current_time = 1_700_000_000.0
    monkeypatch.setattr("chunk_me.core.rate_limit.time.time", lambda: current_time)
    headers = auth_headers(role="demo", session_id="rl-degraded")

    async with make_client(
        settings_overrides={"rate_limit_requests_per_minute": 2, "rate_limit_window_seconds": 60}
    ) as (app, client):
        _mount_test_rl_route(app)

        first = await client.get("/api/v1/_test/rl", headers=headers)
        assert first.status_code == 200
        assert first.headers["X-RateLimit-Degraded"] == "memory"
        assert first.headers["X-RateLimit-Remaining"] == "1"

        second = await client.get("/api/v1/_test/rl", headers=headers)
        assert second.status_code == 200
        assert second.headers["X-RateLimit-Remaining"] == "0"

        blocked = await client.get("/api/v1/_test/rl", headers=headers)
        assert blocked.status_code == 429
        assert blocked.headers["X-RateLimit-Degraded"] == "memory"

        # Expensive LLM/embedding route and /auth/login fail closed with 503 when Redis is down.
        arena_resp = await client.post(
            "/api/v1/arena/stream",
            headers=headers,
            json={
                "mode": "model_comparison",
                "document_id": str(uuid4()),
                "index_a_id": str(uuid4()),
                "model_a": "gemini-3.5-flash-lite",
                "model_b": "gemini-3.5-flash",
                "query": "Test fail closed",
            },
        )
        assert arena_resp.status_code == 503
        assert arena_resp.headers["Retry-After"] == "5"

        login_resp = await client.post(
            "/api/v1/auth/login",
            json={"passcode": "test-demo-passcode"},
        )
        assert login_resp.status_code == 503
        assert login_resp.headers["Retry-After"] == "5"


def test_in_memory_rate_limiter_evicts_oldest_key_at_max_keys() -> None:
    limiter = InMemorySlidingWindowRateLimiter(max_keys=2)
    assert limiter.check("k1", limit=5, window_seconds=60).allowed is True
    assert limiter.check("k2", limit=5, window_seconds=60).allowed is True
    assert limiter.check("k3", limit=5, window_seconds=60).allowed is True
    assert list(limiter._windows.keys()) == ["k2", "k3"]


async def test_secondary_ip_rate_limit_blocks_fresh_session_rotation_on_upload(
    test_app: FastAPI,
    make_client: Callable[..., Any],
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    from chunk_me.api.v1.documents import get_profiler_agent
    from chunk_me.core.database import get_db_session
    from tests.conftest import StubProfilerAgent

    fake_db = FakeAsyncSession()

    async def _override_db() -> Any:
        yield fake_db

    test_app.dependency_overrides[get_db_session] = _override_db
    test_app.dependency_overrides[get_profiler_agent] = lambda: StubProfilerAgent(fake_db)

    try:
        async with make_client(app=test_app, client_addr=("203.0.113.88", 9001)) as (_, client):
            client_typed: AsyncClient = client
            for idx in range(10):
                resp = await client_typed.post(
                    "/api/v1/documents/upload",
                    headers=auth_headers(role="demo", session_id=f"rotated-sess-{idx}"),
                    files={"file": (f"note-{idx}.md", b"# Note\nBody", "text/markdown")},
                )
                assert resp.status_code == 201

            blocked = await client_typed.post(
                "/api/v1/documents/upload",
                headers=auth_headers(role="demo", session_id="rotated-sess-11"),
                files={"file": ("note-11.md", b"# Note\nBody", "text/markdown")},
            )
            assert blocked.status_code == 429
    finally:
        test_app.dependency_overrides.clear()
