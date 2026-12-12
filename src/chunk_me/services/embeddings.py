"""Gemini embedding service with Redis caching, batching, concurrency limits, and retries."""

import asyncio
import contextlib
import hashlib
import inspect
import json
import random
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Literal, Protocol

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from redis.asyncio import Redis

from chunk_me.core.budget import (
    EMBEDDING_COST_PER_1M_TOKENS_USD,
    BudgetReservation,
    DailyBudgetTracker,
)
from chunk_me.core.config import Settings
from chunk_me.core.logging import get_logger

EmbeddingTaskType = Literal["RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY", "SEMANTIC_SIMILARITY"]
BatchEmbedFn = Callable[[Sequence[str], EmbeddingTaskType], Awaitable[list[list[float]]]]

_TRANSIENT_HTTP_CODES = frozenset({429, 500, 502, 503, 504})
_RETRY_IN_RE = re.compile(r"retry in (\d+(?:\.\d+)?)s", re.IGNORECASE)
_RETRY_DELAY_RE = re.compile(
    r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s",
    re.IGNORECASE,
)


class EmbeddingServiceError(RuntimeError):
    """Raised when embedding generation fails or returns malformed vectors."""


class MissingEmbeddingApiKeyError(EmbeddingServiceError):
    """Raised when Gemini API embedding is requested without ``GEMINI_API_KEY`` configured."""


class EmbeddingProvider(Protocol):
    """Protocol implemented by embedding providers used by chunkers and indexing."""

    @property
    def model_name(self) -> str:
        """Return the active embedding model identifier."""
        ...

    @property
    def dimensions(self) -> int:
        """Return the expected embedding vector dimensionality."""
        ...

    async def embed_texts(
        self,
        texts: Sequence[str],
        *,
        task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        """Embed a sequence of texts preserving input order."""
        ...

    async def embed_query(self, query: str) -> list[float]:
        """Embed a single retrieval query string."""
        ...


def _is_retryable_error(exc: BaseException) -> bool:
    """Identify transient network, timeout, and rate-limit/5xx Gemini API errors."""
    if isinstance(exc, (TimeoutError, ConnectionError, OSError, genai_errors.ServerError)):
        return True
    if isinstance(exc, genai_errors.APIError):
        return exc.code in _TRANSIENT_HTTP_CODES
    return False


def extract_quota_retry_delay(
    exc: BaseException,
    *,
    max_wait_seconds: float = 75.0,
) -> float | None:
    """Parse Gemini's retryDelay hint (+2s buffer) on 429 / RESOURCE_EXHAUSTED errors."""
    is_quota = isinstance(exc, genai_errors.APIError) and exc.code == 429
    text = str(exc)
    if not is_quota and "429" not in text and "RESOURCE_EXHAUSTED" not in text:
        return None

    for pattern in (_RETRY_IN_RE, _RETRY_DELAY_RE):
        match = pattern.search(text)
        if match is not None:
            hinted = float(match.group(1)) + 2.0
            return min(max(hinted, 5.0), max_wait_seconds)
    return min(60.0, max_wait_seconds)


def build_embedding_cache_key(
    *,
    model: str,
    dimensions: int,
    task_type: EmbeddingTaskType,
    text: str,
) -> str:
    """Construct the canonical versioned Redis cache key for an embedding vector."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return f"emb:v1:{model}:{dimensions}:{task_type}:{digest}"


class GeminiEmbeddingService:
    """Async batched Gemini embedding service backed by Redis cache and bounded concurrency."""

    def __init__(
        self,
        settings: Settings,
        *,
        redis_client: Redis | None = None,
        genai_client: genai.Client | None = None,
        batch_embed_fn: BatchEmbedFn | None = None,
        budget_tracker: DailyBudgetTracker | None = None,
        max_retries: int = 4,
        max_quota_retry_wait_seconds: float = 75.0,
    ) -> None:
        self._model = settings.embedding_model
        self._dimensions = settings.embedding_dimensions
        self._batch_size = settings.embedding_batch_size
        self._concurrency = settings.embedding_concurrency
        self._cache_ttl_seconds = settings.embedding_cache_ttl_seconds
        self._timeout_seconds = settings.embedding_timeout_seconds
        self._max_retries = max(1, max_retries)
        self._max_quota_retry_wait_seconds = max(0.0, max_quota_retry_wait_seconds)
        self._redis = redis_client
        self._genai_client = genai_client
        self._batch_embed_fn = batch_embed_fn
        self._budget_tracker = budget_tracker
        self._api_key = (
            settings.gemini_api_key.get_secret_value()
            if settings.gemini_api_key is not None
            else None
        )
        self._semaphore = asyncio.Semaphore(self._concurrency)
        self._cooldown_until = 0.0
        self._logger = get_logger(__name__)

    @property
    def model_name(self) -> str:
        """Return the configured Gemini embedding model name."""
        return self._model

    @property
    def dimensions(self) -> int:
        """Return the configured embedding vector dimensionality (default 768)."""
        return self._dimensions

    def _get_genai_client(self) -> genai.Client:
        if self._genai_client is not None:
            return self._genai_client
        if not self._api_key:
            raise MissingEmbeddingApiKeyError(
                "GEMINI_API_KEY is required to generate embeddings with Gemini."
            )
        self._genai_client = genai.Client(api_key=self._api_key)
        return self._genai_client

    async def _call_provider_batch(
        self,
        batch: Sequence[str],
        task_type: EmbeddingTaskType,
    ) -> list[list[float]]:
        if self._batch_embed_fn is not None:
            return await self._batch_embed_fn(batch, task_type)

        client = self._get_genai_client()
        config = genai_types.EmbedContentConfig(
            task_type=task_type,
            output_dimensionality=self._dimensions,
        )
        response = await client.aio.models.embed_content(
            model=self._model,
            contents=list(batch),
            config=config,
        )
        raw_embeddings = response.embeddings or []
        vectors: list[list[float]] = []
        for item in raw_embeddings:
            if item.values is None:
                raise EmbeddingServiceError("Gemini returned an embedding item with empty values.")
            vectors.append([float(v) for v in item.values])
        return vectors

    async def _embed_batch_with_retry(
        self,
        batch: Sequence[str],
        task_type: EmbeddingTaskType,
    ) -> list[list[float]]:
        vectors: list[list[float]] = []
        for attempt in range(self._max_retries):
            cooldown_remaining = self._cooldown_until - time.monotonic()
            if cooldown_remaining > 0.0:
                await asyncio.sleep(cooldown_remaining)

            try:
                async with self._semaphore, asyncio.timeout(self._timeout_seconds):
                    vectors = await self._call_provider_batch(batch, task_type)
                break
            except Exception as exc:
                is_last = attempt + 1 >= self._max_retries
                quota_delay = extract_quota_retry_delay(
                    exc,
                    max_wait_seconds=self._max_quota_retry_wait_seconds,
                )
                if quota_delay is not None:
                    if is_last:
                        raise
                    self._logger.warning(
                        "embedding_quota_backoff",
                        attempt=attempt + 1,
                        delay_seconds=round(quota_delay, 2),
                    )
                    self._cooldown_until = max(
                        self._cooldown_until,
                        time.monotonic() + quota_delay,
                    )
                    await asyncio.sleep(quota_delay)
                    continue

                if not _is_retryable_error(exc) or is_last:
                    raise

                jitter_delay = min(8.0, 0.5 * (2**attempt)) + random.uniform(0.0, 0.5)
                await asyncio.sleep(jitter_delay)

        if len(vectors) != len(batch):
            raise EmbeddingServiceError(
                f"Expected {len(batch)} embedding vectors, received {len(vectors)}."
            )
        for vec in vectors:
            if len(vec) != self._dimensions:
                raise EmbeddingServiceError(
                    f"Expected {self._dimensions}-dim vector, received {len(vec)}."
                )
        return vectors

    async def _read_cache(self, keys: list[str]) -> dict[str, list[float]]:
        if self._redis is None or not keys:
            return {}
        try:
            raw_call = self._redis.mget(keys)
            raw_values: list[Any] = await raw_call if inspect.isawaitable(raw_call) else raw_call
        except Exception as exc:
            self._logger.warning("embedding_cache_read_failed", error=str(exc))
            return {}

        hits: dict[str, list[float]] = {}
        for key, raw in zip(keys, raw_values, strict=True):
            if raw is None:
                continue
            try:
                decoded = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
                parsed = json.loads(decoded)
                if isinstance(parsed, list) and len(parsed) == self._dimensions:
                    hits[key] = [float(v) for v in parsed]
            except Exception:
                continue
        return hits

    async def _write_cache(self, entries: dict[str, list[float]]) -> None:
        if self._redis is None or not entries:
            return
        try:
            async with self._redis.pipeline(transaction=False) as pipe:
                for key, vector in entries.items():
                    pipe.set(key, json.dumps(vector), ex=self._cache_ttl_seconds)
                await pipe.execute()
        except Exception as exc:
            self._logger.warning("embedding_cache_write_failed", error=str(exc))

    async def embed_texts(
        self,
        texts: Sequence[str],
        *,
        task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        """Embed texts using Redis cache hits and semaphore-bounded Gemini batches."""
        if not texts:
            return []

        input_keys = [
            build_embedding_cache_key(
                model=self._model,
                dimensions=self._dimensions,
                task_type=task_type,
                text=text,
            )
            for text in texts
        ]

        unique_keys: list[str] = []
        unique_text_by_key: dict[str, str] = {}
        for key, text in zip(input_keys, texts, strict=True):
            if key not in unique_text_by_key:
                unique_keys.append(key)
                unique_text_by_key[key] = text

        cached_vectors = await self._read_cache(unique_keys)
        missing_keys = [key for key in unique_keys if key not in cached_vectors]

        if missing_keys:
            batches = [
                missing_keys[i : i + self._batch_size]
                for i in range(0, len(missing_keys), self._batch_size)
            ]

            async def _run_and_cache_batch(batch_keys: list[str]) -> None:
                batch_texts = [unique_text_by_key[key] for key in batch_keys]
                est_tokens = max(1, sum(len(text) for text in batch_texts) // 4)
                est_cost = (est_tokens / 1_000_000.0) * EMBEDDING_COST_PER_1M_TOKENS_USD
                reservation: BudgetReservation | None = None
                if self._budget_tracker is not None:
                    reservation = await self._budget_tracker.reserve(est_cost)
                    if not reservation.allowed:
                        raise EmbeddingServiceError("Daily global AI budget cap reached.")

                succeeded = False
                try:
                    vectors = await self._embed_batch_with_retry(batch_texts, task_type)
                    newly_computed = dict(zip(batch_keys, vectors, strict=True))
                    cached_vectors.update(newly_computed)
                    await self._write_cache(newly_computed)
                    succeeded = True
                finally:
                    if (
                        self._budget_tracker is not None
                        and reservation is not None
                        and reservation.allowed
                    ):
                        with contextlib.suppress(Exception):
                            await self._budget_tracker.reconcile(
                                reservation,
                                actual_usd=est_cost if succeeded else 0.0,
                            )

            await asyncio.gather(*[_run_and_cache_batch(batch_keys) for batch_keys in batches])

        return [cached_vectors[key] for key in input_keys]

    async def embed_query(self, query: str) -> list[float]:
        """Embed a single search query with ``RETRIEVAL_QUERY`` task type."""
        vectors = await self.embed_texts([query], task_type="RETRIEVAL_QUERY")
        return vectors[0]
