"""Unit tests for GET /api/v1/health and iframe security headers."""

from typing import cast

from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from chunk_me.core.config import Settings
from chunk_me.main import create_app
from tests.conftest import FakeAsyncEngine, FakeRedis


async def test_health_ok_and_allows_iframe_embedding(async_client: AsyncClient) -> None:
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


async def test_health_returns_503_when_postgres_fails(
    async_client: AsyncClient,
    fake_db_engine: FakeAsyncEngine,
) -> None:
    fake_db_engine.healthy = False

    response = await async_client.get("/api/v1/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["postgres"]["status"] == "error"
    assert body["dependencies"]["redis"]["status"] == "ok"


async def test_health_returns_503_when_redis_fails(
    async_client: AsyncClient,
    fake_redis: FakeRedis,
) -> None:
    fake_redis.healthy = False

    response = await async_client.get("/api/v1/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["postgres"]["status"] == "ok"
    assert body["dependencies"]["redis"]["status"] == "error"


async def test_x_frame_options_deny_emitted_when_iframe_disabled(
    test_settings: Settings,
    fake_redis: FakeRedis,
    fake_db_engine: FakeAsyncEngine,
) -> None:
    locked_settings = test_settings.model_copy(update={"allow_iframe_embedding": False})
    locked_app = create_app(locked_settings)
    locked_app.state.redis_client = fake_redis
    locked_app.state.db_engine = fake_db_engine

    async with AsyncClient(
        transport=ASGITransport(app=locked_app),
        base_url="http://testserver",
    ) as client:
        response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.headers.get("X-Frame-Options") == "DENY"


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


async def test_health_sanitizes_dependency_errors_in_production(
    test_settings: Settings,
    fake_redis: FakeRedis,
    fake_db_engine: FakeAsyncEngine,
) -> None:
    fake_db_engine.healthy = False
    fake_redis.healthy = False
    prod_settings = test_settings.model_copy(
        update={
            "app_env": "production",
            "health_cache_ttl_seconds": 0.0,
            "allow_iframe_embedding": False,
        }
    )
    prod_app = create_app(prod_settings)
    prod_app.state.redis_client = cast(Redis, fake_redis)
    prod_app.state.db_engine = cast(AsyncEngine, fake_db_engine)

    async with AsyncClient(
        transport=ASGITransport(app=prod_app),
        base_url="http://testserver",
    ) as client:
        resp = await client.get("/api/v1/health")

    assert resp.status_code == 503
    body = resp.json()
    assert body["dependencies"]["postgres"]["detail"] == "Database unavailable"
    assert body["dependencies"]["redis"]["detail"] == "Redis unavailable"
    assert "Fake" not in str(body)
    assert resp.headers.get("Strict-Transport-Security") == "max-age=31536000; includeSubDomains"
    assert "frame-ancestors 'none'" in resp.headers.get("Content-Security-Policy", "")
    assert "camera=()" in resp.headers.get("Permissions-Policy", "")


async def test_health_ttl_cache_avoids_repeated_probes(
    test_settings: Settings,
    fake_redis: FakeRedis,
    fake_db_engine: FakeAsyncEngine,
) -> None:
    cached_settings = test_settings.model_copy(update={"health_cache_ttl_seconds": 5.0})
    cached_app = create_app(cached_settings)
    cached_app.state.redis_client = cast(Redis, fake_redis)
    cached_app.state.db_engine = cast(AsyncEngine, fake_db_engine)

    async with AsyncClient(
        transport=ASGITransport(app=cached_app),
        base_url="http://testserver",
    ) as client:
        first = await client.get("/api/v1/health")
        assert first.status_code == 200
        fake_db_engine.healthy = False
        second = await client.get("/api/v1/health")
        assert second.status_code == 200
        assert second.json()["status"] == "ok"


async def test_security_headers_respect_iframe_and_non_prod_hsts(
    async_client: AsyncClient,
) -> None:
    resp = await async_client.get("/api/v1/health")
    csp = resp.headers.get("Content-Security-Policy", "")
    assert "default-src 'self'" in csp
    assert "object-src 'none'" in csp
    assert "frame-ancestors" not in csp
    assert "Permissions-Policy" in resp.headers
    assert "Strict-Transport-Security" not in resp.headers

    docs_resp = await async_client.get("/docs")
    assert docs_resp.status_code == 200
    assert "Content-Security-Policy" not in docs_resp.headers


async def test_production_disables_openapi_and_demo_routes_and_sanitizes_request_id(
    test_settings: Settings,
    fake_redis: FakeRedis,
    fake_db_engine: FakeAsyncEngine,
) -> None:
    prod_settings = test_settings.model_copy(
        update={
            "app_env": "production",
            "health_cache_ttl_seconds": 0.0,
            "allow_iframe_embedding": False,
        }
    )
    prod_app = create_app(prod_settings)
    prod_app.state.redis_client = cast(Redis, fake_redis)
    prod_app.state.db_engine = cast(AsyncEngine, fake_db_engine)

    async with AsyncClient(
        transport=ASGITransport(app=prod_app),
        base_url="http://testserver",
    ) as client:
        for hidden_path in ("/docs", "/redoc", "/openapi.json", "/api/v1/sse/demo"):
            resp = await client.get(hidden_path)
            assert resp.status_code == 404

        valid_id_resp = await client.get("/livez", headers={"X-Request-ID": "req-123_abc.42"})
        assert valid_id_resp.headers.get("X-Request-ID") == "req-123_abc.42"

        bad_id = "bad id with spaces " + ("x" * 80)
        sanitized_resp = await client.get("/livez", headers={"X-Request-ID": bad_id})
        returned_id = sanitized_resp.headers.get("X-Request-ID")
        assert returned_id is not None
        assert returned_id != bad_id
        assert len(returned_id) == 32
