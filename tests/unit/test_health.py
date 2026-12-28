"""Unit tests for GET /api/v1/health, /livez, and security headers."""

from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import FakeAsyncEngine, FakeRedis


async def test_health_ok_and_security_headers(async_client: AsyncClient) -> None:
    response = await async_client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["environment"] == "test"
    assert body["dependencies"]["postgres"]["status"] == "ok"
    assert body["dependencies"]["redis"]["status"] == "ok"
    assert "X-Request-ID" in response.headers
    assert response.headers.get("X-Content-Type-Options") == "nosniff"
    assert "X-Frame-Options" not in response.headers
    csp = response.headers.get("Content-Security-Policy", "")
    assert "default-src 'self'" in csp
    assert "object-src 'none'" in csp
    assert "frame-ancestors" not in csp
    assert "Permissions-Policy" in response.headers
    assert "Strict-Transport-Security" not in response.headers

    docs_resp = await async_client.get("/docs")
    assert docs_resp.status_code == 200
    assert "Content-Security-Policy" not in docs_resp.headers


@pytest.mark.parametrize("failing_dep", ["postgres", "redis"])
async def test_health_returns_503_when_dependency_fails(
    async_client: AsyncClient,
    fake_db_engine: FakeAsyncEngine,
    fake_redis: FakeRedis,
    failing_dep: str,
) -> None:
    if failing_dep == "postgres":
        fake_db_engine.healthy = False
        other_dep = "redis"
    else:
        fake_redis.healthy = False
        other_dep = "postgres"

    response = await async_client.get("/api/v1/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["dependencies"][failing_dep]["status"] == "error"
    assert body["dependencies"][other_dep]["status"] == "ok"


async def test_livez_endpoints_stay_healthy_without_dependencies(
    async_client: AsyncClient,
    fake_db_engine: FakeAsyncEngine,
    fake_redis: FakeRedis,
) -> None:
    fake_db_engine.healthy = False
    fake_redis.healthy = False

    for path in ("/livez", "/api/v1/livez"):
        resp = await async_client.get(path)
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"


async def test_production_hardens_headers_hides_openapi_and_sanitizes_errors(
    make_client: Callable[..., Any],
    fake_redis: FakeRedis,
    fake_db_engine: FakeAsyncEngine,
) -> None:
    fake_db_engine.healthy = False
    fake_redis.healthy = False

    async with make_client(
        settings_overrides={
            "app_env": "production",
            "health_cache_ttl_seconds": 0.0,
            "allow_iframe_embedding": False,
        }
    ) as (_, client):
        resp = await client.get("/api/v1/health")
        assert resp.status_code == 503
        body = resp.json()
        assert body["dependencies"]["postgres"]["detail"] == "Database unavailable"
        assert body["dependencies"]["redis"]["detail"] == "Redis unavailable"
        assert "Fake" not in str(body)
        assert resp.headers.get("X-Frame-Options") == "DENY"
        assert (
            resp.headers.get("Strict-Transport-Security") == "max-age=31536000; includeSubDomains"
        )
        assert "frame-ancestors 'none'" in resp.headers.get("Content-Security-Policy", "")
        assert "camera=()" in resp.headers.get("Permissions-Policy", "")

        for hidden_path in ("/docs", "/redoc", "/openapi.json"):
            hidden_resp = await client.get(hidden_path)
            assert hidden_resp.status_code == 404

        valid_id_resp = await client.get("/livez", headers={"X-Request-ID": "req-123_abc.42"})
        assert valid_id_resp.headers.get("X-Request-ID") == "req-123_abc.42"

        bad_id = "bad id with spaces " + ("x" * 80)
        sanitized_resp = await client.get("/livez", headers={"X-Request-ID": bad_id})
        returned_id = sanitized_resp.headers.get("X-Request-ID")
        assert returned_id is not None
        assert returned_id != bad_id
        assert len(returned_id) == 32


async def test_health_ttl_cache_avoids_repeated_probes(
    make_client: Callable[..., Any],
    fake_db_engine: FakeAsyncEngine,
) -> None:
    async with make_client(settings_overrides={"health_cache_ttl_seconds": 5.0}) as (_, client):
        first = await client.get("/api/v1/health")
        assert first.status_code == 200
        fake_db_engine.healthy = False
        second = await client.get("/api/v1/health")
        assert second.status_code == 200
        assert second.json()["status"] == "ok"
