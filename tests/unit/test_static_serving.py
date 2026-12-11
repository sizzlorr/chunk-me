"""Unit tests for production static React SPA serving and API route priority."""

from pathlib import Path
from typing import cast

from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from chunk_me.core.config import Settings
from chunk_me.main import create_app
from tests.conftest import FakeAsyncEngine, FakeRedis


def _build_static_dist(root: Path) -> Path:
    dist_dir = root / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>ChunkMe SPA</body></html>", encoding="utf-8")
    (dist_dir / "favicon.svg").write_text("<svg></svg>", encoding="utf-8")
    (assets_dir / "app-123.js").write_text("console.log('chunkme');", encoding="utf-8")
    return dist_dir


async def test_static_spa_serving_and_api_priority(
    tmp_path: Path,
    test_settings: Settings,
    fake_redis: FakeRedis,
    fake_db_engine: FakeAsyncEngine,
) -> None:
    dist_dir = _build_static_dist(tmp_path)
    secret_outside = tmp_path / "secret.txt"
    secret_outside.write_text("do-not-expose", encoding="utf-8")

    spa_settings = test_settings.model_copy(
        update={
            "serve_static": True,
            "static_dir": str(dist_dir),
            "allow_iframe_embedding": True,
        }
    )
    app = create_app(spa_settings)
    app.state.redis_client = cast(Redis, fake_redis)
    app.state.db_engine = cast(AsyncEngine, fake_db_engine)

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        root_resp = await client.get("/")
        assert root_resp.status_code == 200
        assert "ChunkMe SPA" in root_resp.text
        assert root_resp.headers.get("Cache-Control") == "no-cache"
        assert root_resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
        assert "X-Frame-Options" not in root_resp.headers

        asset_resp = await client.get("/assets/app-123.js")
        assert asset_resp.status_code == 200
        assert "console.log('chunkme')" in asset_resp.text

        favicon_resp = await client.get("/favicon.svg")
        assert favicon_resp.status_code == 200
        assert "<svg></svg>" in favicon_resp.text

        fallback_resp = await client.get("/arena/trial-42")
        assert fallback_resp.status_code == 200
        assert "ChunkMe SPA" in fallback_resp.text

        traversal_resp = await client.get("/../secret.txt")
        assert "do-not-expose" not in traversal_resp.text

        health_resp = await client.get("/api/v1/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["status"] == "ok"

        missing_api = await client.get("/api/v1/does-not-exist")
        assert missing_api.status_code == 404
        assert missing_api.json()["detail"] == "Not Found"


async def test_root_returns_404_when_serve_static_disabled(async_client: AsyncClient) -> None:
    response = await async_client.get("/")
    assert response.status_code == 404
