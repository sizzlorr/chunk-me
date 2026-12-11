"""Unit tests for GeminiEmbeddingService caching, batching, concurrency, and retries."""

import asyncio
from collections.abc import Sequence
from typing import cast

import pytest
from pydantic import SecretStr
from redis.asyncio import Redis

from chunk_me.core.config import Settings
from chunk_me.services.embeddings import (
    EmbeddingServiceError,
    EmbeddingTaskType,
    GeminiEmbeddingService,
    MissingEmbeddingApiKeyError,
    build_embedding_cache_key,
    extract_quota_retry_delay,
)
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

    async def slow_batch(batch: Sequence[str], task_type: EmbeddingTaskType) -> list[list[float]]:
        nonlocal active, max_active
        _ = task_type
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.02)
        active -= 1
        return [_make_vec(1.0) for _ in batch]

    service = GeminiEmbeddingService(
        _make_settings(batch_size=2, concurrency=2),
        batch_embed_fn=slow_batch,
    )
    texts = [f"item-{i}" for i in range(10)]
    vectors = await service.embed_texts(texts)

    assert len(vectors) == 10
    assert max_active == 2


async def test_embedding_retries_transient_errors_and_embed_query() -> None:
    """Transient TimeoutErrors are retried and embed_query passes RETRIEVAL_QUERY."""
    attempts = 0
    seen_task_types: list[EmbeddingTaskType] = []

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
        max_quota_retry_wait_seconds=0.01,
    )
    vectors = await service.embed_texts(["one", "two"])
    assert attempts == 2
    assert len(vectors) == 2
