"""Shared pytest fixtures and offline fakes for ChunkMe tests."""

import math
from collections import defaultdict
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, Literal, cast
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from chunk_me.core.config import Settings, get_settings
from chunk_me.core.security import create_access_token
from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle
from chunk_me.schemas.chunking import ChunkingConfig, RecursiveConfig
from chunk_me.schemas.profiler import DocumentFeatures, ProfilerRecommendation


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


class FakeScalarResult:
    """Minimal SQLAlchemy Result wrapper exposing ``all()``, ``first()``, and iteration."""

    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalars(self) -> "FakeScalarResult":
        return self

    def all(self) -> list[Any]:
        return list(self._items)

    def first(self) -> Any:
        return self._items[0] if self._items else None

    def scalar_one_or_none(self) -> Any:
        return self._items[0] if self._items else None

    def __iter__(self) -> Any:
        return iter(self._items)


class FakeAsyncSession:
    """Lightweight async SQLAlchemy session fake shared across offline unit tests."""

    def __init__(
        self,
        *,
        scalar_value: Any = None,
        scalars_values: list[Any] | None = None,
    ) -> None:
        self.added: list[Any] = []
        self.deleted: list[Any] = []
        self.committed = 0
        self.flushed = 0
        self.rolled_back = 0
        self.executed_statements: list[Any] = []
        self.scalar_statements: list[Any] = []
        self.next_scalar: Any = scalar_value
        self.next_scalar_queue: list[Any] = []
        self.next_scalars: list[Any] = list(scalars_values or [])

    def add(self, obj: Any) -> None:
        if getattr(obj, "id", None) is None:
            obj.id = uuid4()
        if getattr(obj, "created_at", None) is None and hasattr(obj, "created_at"):
            obj.created_at = datetime.now(tz=UTC)
        self.added.append(obj)

    def add_all(self, objs: list[Any]) -> None:
        for obj in objs:
            self.add(obj)

    async def flush(self) -> None:
        self.flushed += 1

    async def commit(self) -> None:
        self.committed += 1

    async def rollback(self) -> None:
        self.rolled_back += 1

    async def refresh(self, _obj: Any) -> None:
        return None

    async def delete(self, obj: Any) -> None:
        self.deleted.append(obj)

    async def scalar(self, stmt: Any) -> Any:
        self.scalar_statements.append(stmt)
        if self.next_scalar_queue:
            return self.next_scalar_queue.pop(0)
        return self.next_scalar

    async def scalars(self, stmt: Any) -> FakeScalarResult:
        self.executed_statements.append(stmt)
        return FakeScalarResult(self.next_scalars)

    async def execute(self, stmt: Any, _params: Any = None) -> FakeScalarResult:
        self.executed_statements.append(stmt)
        return FakeScalarResult(self.next_scalars)


def make_document_features(**overrides: Any) -> DocumentFeatures:
    """Build a valid DocumentFeatures instance with sensible defaults for unit tests."""
    base: dict[str, Any] = {
        "char_count": 120,
        "word_count": 20,
        "token_count": 25,
        "page_count": 1,
        "paragraph_count": 2,
        "avg_paragraph_tokens": 12.5,
        "header_count": 1,
        "header_density_per_1k_tokens": 40.0,
        "max_header_depth": 1,
        "code_block_count": 0,
        "code_ratio": 0.0,
        "table_line_count": 0,
        "table_ratio": 0.0,
        "list_item_count": 0,
        "detected_format": "markdown",
    }
    base.update(overrides)
    return DocumentFeatures.model_validate(base)


class StubProfilerAgent:
    """Shared offline ProfilerAgent stub matching the production ProfilerAgent contract."""

    def __init__(
        self,
        *,
        pending_rec: ProfilerRecommendation | None = None,
        pending_features: DocumentFeatures | None = None,
        approved_index_id: UUID | None = None,
    ) -> None:
        self.pending_rec = pending_rec or ProfilerRecommendation(
            recommended_config=RecursiveConfig(chunk_size=512, chunk_overlap=64),
            reasoning="Stub recommendation.",
            confidence=0.8,
        )
        self.pending_features = pending_features or make_document_features()
        self.approved_index_id = approved_index_id or uuid4()
        self.start_kwargs: list[dict[str, Any]] = []
        self.approved_calls: list[tuple[str, ChunkingConfig, str | None]] = []

    async def start_profile(
        self,
        *,
        document_id: UUID,
        filename: str,
        content_type: str,
        page_count: int,
        raw_text: str,
        header_footer_blocks_stripped: int = 0,
        header_footer_samples: list[str] | None = None,
        figure_count: int = 0,
        figure_samples: list[str] | None = None,
        thread_id: str | None = None,
    ) -> tuple[str, DocumentFeatures, ProfilerRecommendation]:
        self.start_kwargs.append(
            {
                "document_id": document_id,
                "filename": filename,
                "content_type": content_type,
                "page_count": page_count,
                "raw_text": raw_text,
                "header_footer_blocks_stripped": header_footer_blocks_stripped,
                "header_footer_samples": header_footer_samples,
                "figure_count": figure_count,
                "figure_samples": figure_samples,
                "thread_id": thread_id,
            }
        )
        tid = thread_id or f"thread-{document_id}"
        return tid, self.pending_features, self.pending_rec

    async def get_pending_profile(
        self,
        *,
        thread_id: str,
    ) -> tuple[DocumentFeatures, ProfilerRecommendation] | None:
        _ = thread_id
        return self.pending_features, self.pending_rec

    async def approve_and_enqueue(
        self,
        *,
        thread_id: str,
        approved_config: ChunkingConfig,
        name: str | None = None,
    ) -> UUID:
        self.approved_calls.append((thread_id, approved_config, name))
        return self.approved_index_id


class SpySpan(SpanHandle):
    """Unified observability span spy recording metadata, usage, cost, level, and timing."""

    def __init__(
        self,
        *,
        obs_type: str = "span",
        name: str = "",
        model: str | None = None,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(None)
        self.obs_type = obs_type
        self.name = name
        self.start_model = model
        self.model = model
        self.input_data = input_data
        self.metadata: dict[str, Any] = dict(metadata or {})
        self.output: Any = None
        self.level: str | None = None
        self.status_message: str | None = None
        self.completion_start_time: datetime | None = None
        self.usage_details: dict[str, int] | None = None
        self.cost_details: dict[str, float] | None = None
        self.ended = False
        self.updates: list[dict[str, Any]] = []

    def update(
        self,
        *,
        output: Any = None,
        metadata: dict[str, Any] | None = None,
        model: str | None = None,
        completion_start_time: datetime | None = None,
        usage_details: dict[str, int] | None = None,
        cost_details: dict[str, float] | None = None,
        level: Literal["DEBUG", "DEFAULT", "WARNING", "ERROR"] | None = None,
        status_message: str | None = None,
    ) -> None:
        kwargs: dict[str, Any] = {}
        if output is not None:
            kwargs["output"] = output
            self.output = output
        if metadata is not None:
            kwargs["metadata"] = metadata
            self.metadata.update(metadata)
        if model is not None:
            kwargs["model"] = model
            self.model = model
        if completion_start_time is not None:
            kwargs["completion_start_time"] = completion_start_time
            self.completion_start_time = completion_start_time
        if usage_details is not None:
            kwargs["usage_details"] = usage_details
            self.usage_details = usage_details
        if cost_details is not None:
            kwargs["cost_details"] = cost_details
            self.cost_details = cost_details
        if level is not None:
            kwargs["level"] = level
            self.level = level
        if status_message is not None:
            kwargs["status_message"] = status_message
            self.status_message = status_message
        self.updates.append(kwargs)

    def end(self) -> None:
        self.ended = True


class SpyTrace(TraceHandle):
    """Unified observability trace spy capturing spans, generations, tags, and scores."""

    def __init__(
        self,
        *,
        trace_id: str | None = None,
        name: str = "",
        session_id: str | None = None,
        user_id: str | None = None,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
        tags: list[str] | None = None,
    ) -> None:
        super().__init__(None, None, trace_id=trace_id or f"trace-{uuid4().hex[:12]}")
        self.name = name
        self.session_id = session_id
        self.user_id = user_id
        self.input_data = input_data
        self.output: Any = None
        self.metadata: dict[str, Any] = dict(metadata or {})
        self.tags: list[str] = list(tags or [])
        self.level: str | None = None
        self.status_message: str | None = None
        self.spans: list[SpySpan] = []
        self.generations: list[SpySpan] = []
        self.scores: list[dict[str, Any]] = []
        self.updates: list[dict[str, Any]] = []
        self.ended = False

    def update(
        self,
        *,
        output: Any = None,
        metadata: dict[str, Any] | None = None,
        level: Literal["DEBUG", "DEFAULT", "WARNING", "ERROR"] | None = None,
        status_message: str | None = None,
    ) -> None:
        kwargs: dict[str, Any] = {}
        if output is not None:
            kwargs["output"] = output
            self.output = output
        if metadata is not None:
            kwargs["metadata"] = metadata
            self.metadata.update(metadata)
        if level is not None:
            kwargs["level"] = level
            self.level = level
        if status_message is not None:
            kwargs["status_message"] = status_message
            self.status_message = status_message
        self.updates.append(kwargs)

    def start_span(
        self,
        name: str,
        *,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> SpanHandle:
        span = SpySpan(obs_type="span", name=name, input_data=input_data, metadata=metadata)
        self.spans.append(span)
        return span

    def start_generation(
        self,
        name: str,
        *,
        model: str,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> SpanHandle:
        gen = SpySpan(
            obs_type="generation",
            name=name,
            model=model,
            input_data=input_data,
            metadata=metadata,
        )
        self.generations.append(gen)
        return gen

    def score(
        self,
        *,
        name: str,
        value: float | str,
        data_type: Literal["NUMERIC", "CATEGORICAL"] = "NUMERIC",
        comment: str | None = None,
    ) -> None:
        self.scores.append(
            {"name": name, "value": value, "data_type": data_type, "comment": comment}
        )

    def end(self) -> None:
        self.ended = True


class SpyObservability(ObservabilityClient):
    """Unified observability client spy recording all created traces."""

    def __init__(self, *, enabled: bool = True) -> None:
        super().__init__(None)
        self._spy_enabled = enabled
        self.traces: list[SpyTrace] = []

    @property
    def enabled(self) -> bool:
        return self._spy_enabled

    def get_trace_url(self, trace_id: str | None) -> str | None:
        return (
            f"https://langfuse.test/traces/{trace_id}" if (self._spy_enabled and trace_id) else None
        )

    async def resolve_trace_url(self, trace_id: str | None) -> str | None:
        return self.get_trace_url(trace_id)

    def start_trace(
        self,
        *,
        name: str,
        session_id: str | None = None,
        user_id: str | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        input_data: Any = None,
    ) -> TraceHandle:
        if not self._spy_enabled:
            return TraceHandle(None, None)
        trace = SpyTrace(
            name=name,
            session_id=session_id,
            user_id=user_id,
            input_data=input_data,
            metadata=metadata,
            tags=tags,
        )
        self.traces.append(trace)
        return trace


def build_auth_headers(
    settings: Settings,
    *,
    role: Literal["demo", "admin"] = "demo",
    session_id: str | None = "sess-1",
) -> dict[str, str]:
    """Return Bearer JWT Authorization headers for offline HTTP tests."""
    token, _ = create_access_token(settings, role=role, session_id=session_id)
    return {"Authorization": f"Bearer {token}"}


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
def auth_headers(
    test_settings: Settings,
) -> Callable[..., dict[str, str]]:
    """Return a factory creating Bearer JWT Authorization headers for test_settings."""

    def _factory(
        *,
        role: Literal["demo", "admin"] = "demo",
        session_id: str | None = "sess-1",
    ) -> dict[str, str]:
        return build_auth_headers(test_settings, role=role, session_id=session_id)

    return _factory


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
def make_client(
    test_settings: Settings,
    fake_redis: FakeRedis,
    fake_db_engine: FakeAsyncEngine,
) -> Callable[..., Any]:
    """Return an async context-manager factory building an AsyncClient with overridden settings."""

    @asynccontextmanager
    async def _factory(
        *,
        settings_overrides: Mapping[str, Any] | None = None,
        client_addr: tuple[str, int] | None = None,
        app: FastAPI | None = None,
    ) -> AsyncIterator[tuple[FastAPI, AsyncClient]]:
        from chunk_me.main import create_app

        target_app = app
        if target_app is None:
            resolved = (
                test_settings.model_copy(update=dict(settings_overrides))
                if settings_overrides
                else test_settings
            )
            target_app = create_app(resolved)
            target_app.state.redis_client = cast(Redis, fake_redis)
            target_app.state.db_engine = cast(AsyncEngine, fake_db_engine)

        transport = (
            ASGITransport(app=target_app, client=client_addr)
            if client_addr is not None
            else ASGITransport(app=target_app)
        )
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield target_app, client

    return _factory


@pytest.fixture
async def async_client(test_app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Yield an AsyncClient talking directly to the ASGI app in memory."""
    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
