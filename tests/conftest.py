"""Shared pytest fixtures and offline fakes for Milestone 1 tests."""

import math
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, cast

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from chunk_me.core.config import Settings, get_settings


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register ``--run-evals`` and pacing options for live DeepEval golden tests."""
    parser.addoption(
        "--run-evals",
        action="store_true",
        default=False,
        help="Run @pytest.mark.eval DeepEval tests against live Postgres and Gemini.",
    )
    parser.addoption(
        "--eval-limit",
        action="store",
        type=int,
        default=0,
        help="Maximum golden cases to run with --run-evals (0 = all cases).",
    )
    parser.addoption(
        "--eval-rpm",
        action="store",
        type=float,
        default=14.0,
        help="Maximum requests per minute for Gemini calls during --run-evals.",
    )
    parser.addoption(
        "--eval-dataset",
        action="store",
        type=str,
        default="",
        help=(
            "Path to a golden eval JSON file (array of cases or single exported case object). "
            "Defaults to tests/evals/golden_dataset.json."
        ),
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip ``@pytest.mark.eval`` tests unless ``--run-evals`` is explicitly provided."""
    if config.getoption("--run-evals"):
        return
    skip_eval = pytest.mark.skip(reason="Pass --run-evals to execute live DeepEval suite.")
    for item in items:
        if "eval" in item.keywords:
            item.add_marker(skip_eval)


class _FakeRedisPipeline:
    """Minimal async Redis pipeline fake recording SET commands."""

    def __init__(self, redis_fake: "FakeRedis") -> None:
        self._redis = redis_fake
        self._ops: list[tuple[str, str, int | None]] = []

    async def __aenter__(self) -> "_FakeRedisPipeline":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    def set(self, key: str, value: str, *, ex: int | None = None) -> "_FakeRedisPipeline":
        self._ops.append((key, value, ex))
        return self

    async def execute(self) -> list[bool]:
        if not self._redis.healthy:
            raise ConnectionError("Redis unavailable")
        for key, value, ex in self._ops:
            self._redis.kv[key] = value
            self._redis.kv_ttls[key] = ex
        return [True] * len(self._ops)


class FakeRedis:
    """In-memory async Redis fake supporting ping, KV cache, and sliding-window Lua eval."""

    def __init__(self, *, healthy: bool = True) -> None:
        self.healthy = healthy
        self._windows: dict[str, list[tuple[str, int]]] = defaultdict(list)
        self.kv: dict[str, str] = {}
        self.kv_ttls: dict[str, int | None] = {}

    async def ping(self) -> bool:
        if not self.healthy:
            raise ConnectionError("Redis unavailable")
        return True

    async def get(self, key: str) -> str | None:
        if not self.healthy:
            raise ConnectionError("Redis unavailable")
        return self.kv.get(key)

    async def set(self, key: str, value: str, *, ex: int | None = None) -> bool:
        if not self.healthy:
            raise ConnectionError("Redis unavailable")
        self.kv[key] = value
        self.kv_ttls[key] = ex
        return True

    async def delete(self, *keys: str) -> int:
        if not self.healthy:
            raise ConnectionError("Redis unavailable")
        removed = 0
        for key in keys:
            if key in self.kv:
                del self.kv[key]
                self.kv_ttls.pop(key, None)
                removed += 1
        return removed

    async def incrbyfloat(self, key: str, amount: float = 1.0) -> float:
        if not self.healthy:
            raise ConnectionError("Redis unavailable")
        current = float(self.kv.get(key, "0"))
        updated = current + float(amount)
        self.kv[key] = repr(updated)
        return updated

    async def expire(self, key: str, seconds: int) -> bool:
        if not self.healthy:
            raise ConnectionError("Redis unavailable")
        if key not in self.kv:
            return False
        self.kv_ttls[key] = seconds
        return True

    async def mget(self, keys: list[str]) -> list[str | None]:
        if not self.healthy:
            raise ConnectionError("Redis unavailable")
        return [self.kv.get(key) for key in keys]

    def pipeline(self, *, transaction: bool = False) -> _FakeRedisPipeline:
        _ = transaction
        return _FakeRedisPipeline(self)

    async def eval(
        self,
        script: str,
        _numkeys: int,
        key: str,
        *args: str,
    ) -> Any:
        if not self.healthy:
            raise ConnectionError("Redis unavailable")

        if "ZREMRANGEBYSCORE" in script:
            now_ms = int(args[0])
            window_ms = int(args[1])
            limit = int(args[2])
            member = args[3]
            cutoff = now_ms - window_ms

            entries = [(m, ts) for m, ts in self._windows[key] if ts > cutoff]
            self._windows[key] = entries

            if len(entries) >= limit:
                oldest_ts = min(ts for _, ts in entries)
                retry_ms = max(1, math.ceil(oldest_ts + window_ms - now_ms))
                return [0, len(entries), retry_ms]

            entries.append((member, now_ms))
            return [1, len(entries), 0]

        if "INCRBYFLOAT" in script:
            estimate = float(args[0])
            cap = float(args[1])
            ttl = int(args[2])
            current = float(self.kv.get(key, "0"))
            if current >= cap:
                return [0, str(current)]
            updated = round(current + estimate, 8)
            self.kv[key] = f"{updated:.8f}"
            self.kv_ttls[key] = ttl
            return [1, f"{updated:.8f}"]

        if "SET" in script:
            delta = float(args[0])
            ttl = int(args[1])
            current = float(self.kv.get(key, "0"))
            updated = max(0.0, round(current + delta, 8))
            self.kv[key] = f"{updated:.8f}"
            self.kv_ttls[key] = ttl
            return f"{updated:.8f}"

        raise NotImplementedError("Unsupported Lua script in FakeRedis")

    async def aclose(self) -> None:
        return None


class _FakeConnection:
    def __init__(self, *, healthy: bool) -> None:
        self._healthy = healthy

    async def execute(self, _statement: object) -> None:
        if not self._healthy:
            raise ConnectionError("Postgres unavailable")


class FakeAsyncEngine:
    """Minimal AsyncEngine substitute for offline healthcheck tests."""

    def __init__(self, *, healthy: bool = True) -> None:
        self.healthy = healthy

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[_FakeConnection]:
        yield _FakeConnection(healthy=self.healthy)

    async def dispose(self) -> None:
        return None


@pytest.fixture(autouse=True)
def isolate_settings_from_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent local .env files on disk from leaking into offline unit tests."""
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    get_settings.cache_clear()


@pytest.fixture
def test_settings() -> Settings:
    """Return isolated Settings configured for deterministic unit tests."""
    return Settings(
        app_env="test",
        debug=False,
        demo_passcode=SecretStr("test-demo-passcode"),
        admin_passcode=SecretStr("test-admin-passcode"),
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
        jwt_ttl_hours=1,
        rate_limit_requests_per_minute=30,
        rate_limit_window_seconds=60,
        health_cache_ttl_seconds=0.0,
        gemini_api_key=None,
        openrouter_api_key=None,
        langfuse_public_key=None,
        langfuse_secret_key=None,
        allow_iframe_embedding=True,
    )


@pytest.fixture
def fake_redis() -> FakeRedis:
    """Return a healthy FakeRedis instance."""
    return FakeRedis(healthy=True)


@pytest.fixture
def fake_db_engine() -> FakeAsyncEngine:
    """Return a healthy FakeAsyncEngine instance."""
    return FakeAsyncEngine(healthy=True)


@pytest.fixture
def test_app(
    test_settings: Settings,
    fake_redis: FakeRedis,
    fake_db_engine: FakeAsyncEngine,
) -> FastAPI:
    """Create a FastAPI app wired with in-memory DB and Redis fakes."""
    from chunk_me.main import create_app

    application = create_app(test_settings)
    application.state.redis_client = cast(Redis, fake_redis)
    application.state.db_engine = cast(AsyncEngine, fake_db_engine)
    return application


@pytest.fixture
async def async_client(test_app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Yield an AsyncClient talking directly to the ASGI app in memory."""
    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
