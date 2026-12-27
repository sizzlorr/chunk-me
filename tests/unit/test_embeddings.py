"""Unit tests for GeminiEmbeddingService caching, batching, concurrency, and retries."""

import asyncio
from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import httpx
import openai
import pytest
from pydantic import SecretStr
from redis.asyncio import Redis

from chunk_me.core.config import Settings
from chunk_me.db.models import Document, DocumentIndex
from chunk_me.schemas.chunking import RecursiveConfig
from chunk_me.services.embeddings import (
    EmbeddingServiceError,
    EmbeddingTaskType,
    GeminiEmbeddingService,
    MissingEmbeddingApiKeyError,
    OpenRouterEmbeddingService,
    build_embedding_cache_key,
    extract_quota_retry_delay,
)
from chunk_me.services.indexing import IndexingService
from chunk_me.services.retrieval import FusedCandidate, HybridRetrievalService
from tests.conftest import FakeRedis


def _make_vec(head: float, dims: int = 128) -> list[float]:
    vec = [0.0] * dims
    vec[0] = head
    vec[1] = 0.25
    return vec


def _make_settings(
    *,
    batch_size: int = 2,
    concurrency: int = 2,
    dimensions: int = 128,
    api_key: str | None = "test-gemini-key",
) -> Settings:
    return Settings(
        app_env="test",
        gemini_api_key=SecretStr(api_key) if api_key else None,
        embedding_model="gemini-embedding-001",
        embedding_dimensions=dimensions,
        embedding_batch_size=batch_size,
        embedding_concurrency=concurrency,
        embedding_cache_ttl_seconds=3600,
        embedding_timeout_seconds=5.0,
    )


async def test_embedding_cache_deduplication_and_ttl(fake_redis: FakeRedis) -> None:
    """embed_texts caches misses with TTL, deduplicates inputs, and reuses hits."""
    calls: list[list[str]] = []

    async def fake_batch(batch: Sequence[str], task_type: EmbeddingTaskType) -> list[list[float]]:
        _ = task_type
        calls.append(list(batch))
        return [_make_vec(float(len(item))) for item in batch]

    service = GeminiEmbeddingService(
        _make_settings(batch_size=2),
        redis_client=cast(Redis, fake_redis),
        batch_embed_fn=fake_batch,
    )

    first = await service.embed_texts(["alpha", "beta", "alpha"])
    assert len(calls) == 1
    assert calls[0] == ["alpha", "beta"]
    assert first[0] == first[2] == _make_vec(5.0)
    assert first[1] == _make_vec(4.0)

    expected_key = build_embedding_cache_key(
        model="gemini-embedding-001",
        dimensions=128,
        task_type="RETRIEVAL_DOCUMENT",
        text="alpha",
    )
    assert expected_key in fake_redis.kv
    assert fake_redis.kv_ttls[expected_key] == 3600

    second = await service.embed_texts(["alpha", "gamma"])
    assert len(calls) == 2
    assert calls[1] == ["gamma"]
    assert second[0] == _make_vec(5.0)
    assert second[1] == _make_vec(5.0)


async def test_embedding_semaphore_bounds_concurrency() -> None:
    """In-flight batch calls never exceed configured embedding_concurrency."""
    active = 0
    max_active = 0
    two_in_flight = asyncio.Event()
    release = asyncio.Event()

    async def slow_batch(batch: Sequence[str], task_type: EmbeddingTaskType) -> list[list[float]]:
        nonlocal active, max_active
        _ = task_type
        active += 1
        max_active = max(max_active, active)
        if not two_in_flight.is_set() and active == 2:
            two_in_flight.set()
            await release.wait()
        elif not two_in_flight.is_set():
            await asyncio.wait_for(two_in_flight.wait(), timeout=2.0)
            await asyncio.sleep(0)
            release.set()
        active -= 1
        return [_make_vec(1.0) for _ in batch]

    service = GeminiEmbeddingService(
        _make_settings(batch_size=2, concurrency=2),
        batch_embed_fn=slow_batch,
    )
    texts = [f"item-{i}" for i in range(6)]
    vectors = await service.embed_texts(texts)

    assert len(vectors) == 6
    assert max_active == 2


async def test_embedding_retries_transient_errors_and_embed_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Transient TimeoutErrors are retried and embed_query passes RETRIEVAL_QUERY."""
    attempts = 0
    seen_task_types: list[EmbeddingTaskType] = []

    async def _noop_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("chunk_me.services.embeddings.asyncio.sleep", _noop_sleep)

    async def flaky_batch(batch: Sequence[str], task_type: EmbeddingTaskType) -> list[list[float]]:
        nonlocal attempts
        attempts += 1
        seen_task_types.append(task_type)
        if attempts == 1:
            raise TimeoutError("transient timeout")
        return [_make_vec(0.5) for _ in batch]

    service = GeminiEmbeddingService(
        _make_settings(),
        batch_embed_fn=flaky_batch,
        max_retries=3,
    )
    vec = await service.embed_query("what is rrf?")

    assert attempts == 2
    assert seen_task_types == ["RETRIEVAL_QUERY", "RETRIEVAL_QUERY"]
    assert vec == _make_vec(0.5)


async def test_embedding_degrades_gracefully_on_redis_failure(fake_redis: FakeRedis) -> None:
    """Redis outage logs a warning and still completes embedding via provider."""
    fake_redis.healthy = False

    async def fake_batch(batch: Sequence[str], _task_type: EmbeddingTaskType) -> list[list[float]]:
        return [_make_vec(0.25) for _ in batch]

    service = GeminiEmbeddingService(
        _make_settings(),
        redis_client=cast(Redis, fake_redis),
        batch_embed_fn=fake_batch,
    )
    assert await service.embed_texts([]) == []
    vectors = await service.embed_texts(["resilient"])
    assert vectors == [_make_vec(0.25)]


async def test_embedding_error_conditions() -> None:
    """Missing API key or mismatched dimensions raise typed EmbeddingServiceError."""
    no_key_service = GeminiEmbeddingService(_make_settings(api_key=None))
    with pytest.raises(MissingEmbeddingApiKeyError):
        await no_key_service.embed_texts(["hello"])

    async def bad_dim_batch(batch: Sequence[str], _t: EmbeddingTaskType) -> list[list[float]]:
        return [[1.0, 2.0] for _ in batch]

    bad_dim_service = GeminiEmbeddingService(
        _make_settings(dimensions=128),
        batch_embed_fn=bad_dim_batch,
    )
    with pytest.raises(EmbeddingServiceError, match="128-dim"):
        await bad_dim_service.embed_texts(["hello"])


async def test_embedding_persists_completed_batches_on_partial_failure(
    fake_redis: FakeRedis,
) -> None:
    """Completed batches write to Redis immediately so a retry skips already-embedded texts."""
    seen_batches: list[list[str]] = []
    fail_gamma = True

    async def flaky_second_batch(
        batch: Sequence[str],
        _task_type: EmbeddingTaskType,
    ) -> list[list[float]]:
        nonlocal fail_gamma
        batch_list = list(batch)
        seen_batches.append(batch_list)
        if fail_gamma and "gamma" in batch_list:
            raise ValueError("simulated permanent batch 2 failure")
        return [_make_vec(float(len(item))) for item in batch_list]

    service = GeminiEmbeddingService(
        _make_settings(batch_size=2, concurrency=1),
        redis_client=cast(Redis, fake_redis),
        batch_embed_fn=flaky_second_batch,
        max_retries=1,
    )

    with pytest.raises(ValueError, match="batch 2 failure"):
        await service.embed_texts(["alpha", "beta", "gamma", "delta"])

    alpha_key = build_embedding_cache_key(
        model="gemini-embedding-001",
        dimensions=128,
        task_type="RETRIEVAL_DOCUMENT",
        text="alpha",
    )
    gamma_key = build_embedding_cache_key(
        model="gemini-embedding-001",
        dimensions=128,
        task_type="RETRIEVAL_DOCUMENT",
        text="gamma",
    )
    assert alpha_key in fake_redis.kv
    assert gamma_key not in fake_redis.kv

    fail_gamma = False
    seen_batches.clear()
    vectors = await service.embed_texts(["alpha", "beta", "gamma", "delta"])
    assert len(vectors) == 4
    assert seen_batches == [["gamma", "delta"]]


async def test_embedding_respects_quota_429_retry_delay() -> None:
    """429 RESOURCE_EXHAUSTED errors parse retryDelay and retry cleanly."""
    assert extract_quota_retry_delay(
        RuntimeError("429 RESOURCE_EXHAUSTED. Please retry in 56.6s. 'retryDelay': '56s'")
    ) == pytest.approx(58.6)
    assert extract_quota_retry_delay(RuntimeError("429 RESOURCE_EXHAUSTED")) == 60.0
    assert extract_quota_retry_delay(RuntimeError("generic failure")) is None

    attempts = 0

    async def quota_then_ok(
        batch: Sequence[str],
        _task_type: EmbeddingTaskType,
    ) -> list[list[float]]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("429 RESOURCE_EXHAUSTED. Please retry in 56s.")
        return [_make_vec(1.0) for _ in batch]

    service = GeminiEmbeddingService(
        _make_settings(batch_size=2, concurrency=1),
        batch_embed_fn=quota_then_ok,
        max_retries=2,
        max_quota_retry_wait_seconds=0.0,
    )
    vectors = await service.embed_texts(["one", "two"])
    assert attempts == 2
    assert len(vectors) == 2


async def test_openrouter_embedding_service_batching_sorting_cache_and_retry(
    fake_redis: FakeRedis,
) -> None:
    """OpenRouterEmbeddingService calls embeddings.create, sorts by index, caches, and retries."""
    calls: list[dict[str, Any]] = []
    attempt_num = 0

    class _FakeEmbeddingsAPI:
        async def create(self, **kwargs: Any) -> Any:
            nonlocal attempt_num
            attempt_num += 1
            calls.append(kwargs)
            if attempt_num == 1:
                req = httpx.Request("POST", "https://openrouter.ai/api/v1/embeddings")
                resp = httpx.Response(429, request=req, headers={"Retry-After": "1"})
                raise openai.RateLimitError("rate limited", response=cast(Any, resp), body=None)
            # Return out-of-order indexes to verify sorting by item.index.
            return SimpleNamespace(
                data=[
                    SimpleNamespace(index=1, embedding=_make_vec(2.0, dims=768)),
                    SimpleNamespace(index=0, embedding=_make_vec(1.0, dims=768)),
                ]
            )

    fake_openai = SimpleNamespace(embeddings=_FakeEmbeddingsAPI())
    settings = Settings(
        app_env="test",
        openrouter_api_key=SecretStr("or-test-key"),
        openrouter_embedding_model="openai/text-embedding-3-small",
        embedding_dimensions=768,
        embedding_batch_size=8,
        embedding_concurrency=2,
        embedding_cache_ttl_seconds=3600,
        embedding_timeout_seconds=5.0,
    )
    service = OpenRouterEmbeddingService(
        settings,
        redis_client=cast(Redis, fake_redis),
        openai_client=cast(openai.AsyncOpenAI, fake_openai),
        max_retries=2,
        max_quota_retry_wait_seconds=0.0,
    )

    vectors = await service.embed_texts(["first", "second"])
    assert attempt_num == 2
    assert calls[1]["model"] == "openai/text-embedding-3-small"
    assert calls[1]["dimensions"] == 768
    assert calls[1]["encoding_format"] == "float"
    assert vectors == [_make_vec(1.0, dims=768), _make_vec(2.0, dims=768)]

    or_key = build_embedding_cache_key(
        model="openai/text-embedding-3-small",
        dimensions=768,
        task_type="RETRIEVAL_DOCUMENT",
        text="first",
    )
    gem_key = build_embedding_cache_key(
        model="gemini-embedding-001",
        dimensions=768,
        task_type="RETRIEVAL_DOCUMENT",
        text="first",
    )
    assert or_key in fake_redis.kv
    assert gem_key not in fake_redis.kv

    no_key_settings = Settings(
        app_env="test",
        openrouter_api_key=None,
        embedding_dimensions=768,
    )
    with pytest.raises(MissingEmbeddingApiKeyError, match="OPENROUTER_API_KEY"):
        await OpenRouterEmbeddingService(no_key_settings).embed_texts(["hello"])


async def test_indexing_and_retrieval_route_to_configured_embedding_provider() -> None:
    """IndexingService and HybridRetrievalService pick Gemini vs OpenRouter per index config."""

    class _StubProvider:
        def __init__(self, name: str, head: float) -> None:
            self._name = name
            self._head = head
            self.embed_texts_calls = 0
            self.embed_query_calls = 0

        @property
        def model_name(self) -> str:
            return self._name

        @property
        def dimensions(self) -> int:
            return 4

        async def embed_texts(
            self,
            texts: Sequence[str],
            *,
            task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
        ) -> list[list[float]]:
            _ = task_type
            self.embed_texts_calls += 1
            return [_make_vec(self._head, dims=4) for _ in texts]

        async def embed_query(self, query: str) -> list[float]:
            _ = query
            self.embed_query_calls += 1
            return _make_vec(self._head, dims=4)

    gem_provider = _StubProvider("gemini-embedding-001", 1.0)
    or_provider = _StubProvider("openai/text-embedding-3-small", 2.0)

    doc_id = uuid4()
    gem_idx_id = uuid4()
    or_idx_id = uuid4()

    class _FakeSession:
        def __init__(self) -> None:
            self.doc = Document(
                id=doc_id,
                session_id="s1",
                is_demo=False,
                filename="notes.md",
                content_type="text/markdown",
                byte_size=20,
                sha256="a" * 64,
                raw_text="Hello world paragraph.",
                page_map=[],
            )
            self.indexes = {
                gem_idx_id: DocumentIndex(
                    id=gem_idx_id,
                    document_id=doc_id,
                    config_hash="g" * 64,
                    strategy="recursive",
                    config={"strategy": "recursive", "chunk_size": 512, "chunk_overlap": 64},
                    status="pending",
                    total_chunks=0,
                    embedded_chunks=0,
                ),
                or_idx_id: DocumentIndex(
                    id=or_idx_id,
                    document_id=doc_id,
                    config_hash="o" * 64,
                    strategy="recursive",
                    config=RecursiveConfig(
                        chunk_size=512,
                        chunk_overlap=64,
                        embedding_provider="openrouter",
                    ).model_dump(mode="json"),
                    status="pending",
                    total_chunks=0,
                    embedded_chunks=0,
                ),
            }
            self.added: list[Any] = []

        async def get(self, model: Any, key: Any) -> Any:
            if model is Document:
                return self.doc
            if model is DocumentIndex:
                return self.indexes.get(key)
            return None

        def add_all(self, rows: Sequence[Any]) -> None:
            self.added.extend(rows)

        async def commit(self) -> None:
            return None

        async def rollback(self) -> None:
            return None

    fake_session = _FakeSession()

    class _SessionFactoryCtx:
        async def __aenter__(self) -> _FakeSession:
            return fake_session

        async def __aexit__(self, *_args: Any) -> None:
            return None

    indexing = IndexingService(
        lambda: _SessionFactoryCtx(),  # type: ignore[arg-type]
        gem_provider,
        embedding_providers={"gemini": gem_provider, "openrouter": or_provider},
    )
    await indexing.process_index(index_id=gem_idx_id)
    await indexing.process_index(index_id=or_idx_id)
    assert gem_provider.embed_texts_calls == 1
    assert or_provider.embed_texts_calls == 1
    assert fake_session.indexes[gem_idx_id].status == "ready"
    assert fake_session.indexes[or_idx_id].status == "ready"

    # Retrieval routes legacy index (missing embedding_provider) -> Gemini, openrouter -> OpenRouter
    seen_query_vecs: list[list[float] | None] = []

    class _RoutingRetrievalService(HybridRetrievalService):
        async def _load_authorized_index(
            self,
            session: Any,
            *,
            document_id: Any,
            index_id: Any,
            session_id: str | None,
        ) -> DocumentIndex:
            _ = (session, document_id, session_id)
            return fake_session.indexes[index_id]

        async def _execute_retrieval_query(
            self,
            session: Any,
            *,
            query_vec: list[float] | None,
            **_kwargs: Any,
        ) -> list[FusedCandidate]:
            _ = session
            seen_query_vecs.append(query_vec)
            return []

        async def _fetch_parents(self, session: Any, parent_ids: set[Any]) -> dict[Any, Any]:
            _ = (session, parent_ids)
            return {}

    retrieval = _RoutingRetrievalService(
        embedding_provider=gem_provider,
        embedding_providers={"gemini": gem_provider, "openrouter": or_provider},
    )
    await retrieval.retrieve(
        None,  # type: ignore[arg-type]
        document_id=doc_id,
        index_id=gem_idx_id,
        query="hello",
        use_reranker=False,
    )
    await retrieval.retrieve(
        None,  # type: ignore[arg-type]
        document_id=doc_id,
        index_id=or_idx_id,
        query="hello",
        use_reranker=False,
    )
    assert gem_provider.embed_query_calls == 1
    assert or_provider.embed_query_calls == 1
    assert seen_query_vecs == [_make_vec(1.0, dims=4), _make_vec(2.0, dims=4)]
