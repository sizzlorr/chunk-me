"""Unit tests for GET /api/v1/health and iframe security headers."""

from httpx import ASGITransport, AsyncClient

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
