"""Unit tests for production static React SPA serving and API route priority."""

from pathlib import Path
from typing import cast

from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from chunk_me.core.config import Settings
from chunk_me.core.security import create_access_token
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
        assert asset_resp.headers.get("Cache-Control") == "public, max-age=31536000, immutable"

        favicon_resp = await client.get("/favicon.svg")
        assert favicon_resp.status_code == 200
        assert "<svg></svg>" in favicon_resp.text
        assert favicon_resp.headers.get("Cache-Control") == "public, max-age=300"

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


async def test_seo_meta_injection_robots_and_sitemap(
    tmp_path: Path,
    test_settings: Settings,
    fake_redis: FakeRedis,
    fake_db_engine: FakeAsyncEngine,
) -> None:
    dist_dir = tmp_path / "dist"
    (dist_dir / "assets").mkdir(parents=True)
    (dist_dir / "index.html").write_text(
        (
            "<!doctype html><html><head>"
            "<!-- SEO_META_START --><title>Default</title><!-- SEO_META_END -->"
            "</head><body><div id='root'></div></body></html>"
        ),
        encoding="utf-8",
    )

    spa_settings = test_settings.model_copy(
        update={
            "serve_static": True,
            "static_dir": str(dist_dir),
            "allow_iframe_embedding": False,
        }
    )
    app = create_app(spa_settings)
    app.state.redis_client = cast(Redis, fake_redis)
    app.state.db_engine = cast(AsyncEngine, fake_db_engine)

    headers = {
        "Host": "chunkme.example.com",
        "X-Forwarded-Proto": "https",
    }

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        robots_resp = await client.get("/robots.txt", headers=headers)
        assert robots_resp.status_code == 200
        assert "text/plain" in robots_resp.headers["content-type"]
        assert "Disallow: /api/" in robots_resp.text
        assert "Sitemap: https://chunkme.example.com/sitemap.xml" in robots_resp.text

        sitemap_resp = await client.get("/sitemap.xml", headers=headers)
        assert sitemap_resp.status_code == 200
        assert "application/xml" in sitemap_resp.headers["content-type"]
        assert "<loc>https://chunkme.example.com/</loc>" in sitemap_resp.text
        assert "<loc>https://chunkme.example.com/results</loc>" in sitemap_resp.text

        home_resp = await client.get("/", headers=headers)
        assert home_resp.status_code == 200
        assert home_resp.headers.get("Cache-Control") == "no-cache"
        assert "text/html" in home_resp.headers["content-type"]
        expected_home_og = (
            '<meta property="og:title" '
            'content="ChunkMe — Adaptive RAG &amp; Model Arena Workbench" />'
        )
        assert expected_home_og in home_resp.text
        assert (
            '<meta property="og:image" content="https://chunkme.example.com/og-image.png" />'
            in home_resp.text
        )
        assert '<link rel="canonical" href="https://chunkme.example.com/" />' in home_resp.text
        assert "/data/results.json" not in home_resp.text

        results_resp = await client.get("/results", headers=headers)
        assert results_resp.status_code == 200
        assert results_resp.headers.get("Cache-Control") == "no-cache"
        assert "text/html" in results_resp.headers["content-type"]
        expected_results_og = (
            '<meta property="og:title" '
            'content="RAG Chunking Strategy Benchmark Results — ChunkMe" />'
        )
        assert expected_results_og in results_resp.text
        assert '<meta property="og:type" content="article" />' in results_resp.text
        assert (
            '<meta property="og:image" content="https://chunkme.example.com/og-results.png" />'
            in results_resp.text
        )
        assert (
            '<link rel="canonical" href="https://chunkme.example.com/results" />'
            in results_resp.text
        )
        assert (
            '<link rel="preload" href="/data/results.json" as="fetch" crossorigin="anonymous" />'
            in results_resp.text
        )


async def test_gzip_compresses_static_assets_but_skips_sse(
    tmp_path: Path,
    test_settings: Settings,
    fake_redis: FakeRedis,
    fake_db_engine: FakeAsyncEngine,
) -> None:
    dist_dir = _build_static_dist(tmp_path)
    (dist_dir / "assets" / "large-bundle.js").write_text(
        "console.log('chunkme-payload');\n" * 120,
        encoding="utf-8",
    )
    data_dir = dist_dir / "data"
    data_dir.mkdir(parents=True)
    (data_dir / "results.json").write_text(
        '{"runs": [' + ",".join(['{"id": 1, "label": "baseline"}'] * 40) + "]}",
        encoding="utf-8",
    )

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
    token, _ = create_access_token(spa_settings, role="demo")

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        js_resp = await client.get(
            "/assets/large-bundle.js",
            headers={"Accept-Encoding": "gzip"},
        )
        assert js_resp.status_code == 200
        assert js_resp.headers.get("content-encoding") == "gzip"
        assert js_resp.headers.get("Cache-Control") == "public, max-age=31536000, immutable"

        json_resp = await client.get(
            "/data/results.json",
            headers={"Accept-Encoding": "gzip"},
        )
        assert json_resp.status_code == 200
        assert json_resp.headers.get("content-encoding") == "gzip"
        assert json_resp.headers.get("Cache-Control") == "public, max-age=300"

        sse_resp = await client.get(
            "/api/v1/sse/demo?chunks=2&delay_ms=0",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept-Encoding": "gzip",
            },
        )
        assert sse_resp.status_code == 200
        assert sse_resp.headers["content-type"].startswith("text/event-stream")
        assert "content-encoding" not in sse_resp.headers


async def test_public_origin_pins_public_base_url_and_host_allowlist(
    tmp_path: Path,
    test_settings: Settings,
    fake_redis: FakeRedis,
    fake_db_engine: FakeAsyncEngine,
) -> None:
    dist_dir = tmp_path / "dist"
    (dist_dir / "assets").mkdir(parents=True)
    (dist_dir / "index.html").write_text(
        "<!doctype html><html><head><!-- SEO_META_START --><!-- SEO_META_END --></head></html>",
        encoding="utf-8",
    )

    pinned_settings = test_settings.model_copy(
        update={
            "serve_static": True,
            "static_dir": str(dist_dir),
            "public_base_url": "https://pinned.chunkme.dev",
        }
    )
    pinned_app = create_app(pinned_settings)
    pinned_app.state.redis_client = cast(Redis, fake_redis)
    pinned_app.state.db_engine = cast(AsyncEngine, fake_db_engine)

    spoof_headers = {
        "Host": "evil.attacker.test",
        "X-Forwarded-Host": "evil.attacker.test",
        "X-Forwarded-Proto": "http",
    }
    async with AsyncClient(
        transport=ASGITransport(app=pinned_app),
        base_url="http://testserver",
    ) as client:
        robots_resp = await client.get("/robots.txt", headers=spoof_headers)
        assert "Sitemap: https://pinned.chunkme.dev/sitemap.xml" in robots_resp.text
        home_resp = await client.get("/", headers=spoof_headers)
        assert '<link rel="canonical" href="https://pinned.chunkme.dev/" />' in home_resp.text

    allowlist_settings = test_settings.model_copy(
        update={
            "serve_static": True,
            "static_dir": str(dist_dir),
            "allowed_public_hosts": ["chunkme.example.com"],
        }
    )
    allowlist_app = create_app(allowlist_settings)
    allowlist_app.state.redis_client = cast(Redis, fake_redis)
    allowlist_app.state.db_engine = cast(AsyncEngine, fake_db_engine)

    async with AsyncClient(
        transport=ASGITransport(app=allowlist_app),
        base_url="http://testserver",
    ) as client:
        spoofed = await client.get(
            "/robots.txt",
            headers={"Host": "evil.attacker.test", "X-Forwarded-Proto": "https"},
        )
        assert "Sitemap: https://chunkme.example.com/sitemap.xml" in spoofed.text

        allowed = await client.get(
            "/robots.txt",
            headers={"Host": "chunkme.example.com", "X-Forwarded-Proto": "https"},
        )
        assert "Sitemap: https://chunkme.example.com/sitemap.xml" in allowed.text


async def test_untrusted_proxy_peer_ignores_forwarded_headers(
    tmp_path: Path,
    test_settings: Settings,
    fake_redis: FakeRedis,
    fake_db_engine: FakeAsyncEngine,
) -> None:
    dist_dir = tmp_path / "dist"
    (dist_dir / "assets").mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>ChunkMe</body></html>", encoding="utf-8")

    strict_settings = test_settings.model_copy(
        update={
            "serve_static": True,
            "static_dir": str(dist_dir),
            "trusted_proxy_cidrs": [],
        }
    )
    app = create_app(strict_settings)
    app.state.redis_client = cast(Redis, fake_redis)
    app.state.db_engine = cast(AsyncEngine, fake_db_engine)

    async with AsyncClient(
        transport=ASGITransport(app=app, client=("198.51.100.10", 12345)),
        base_url="http://testserver",
    ) as client:
        resp = await client.get(
            "/robots.txt",
            headers={
                "Host": "direct.chunkme.dev",
                "X-Forwarded-Host": "spoofed.proxy.test",
                "X-Forwarded-Proto": "https",
            },
        )

    assert "Sitemap: http://direct.chunkme.dev/sitemap.xml" in resp.text
