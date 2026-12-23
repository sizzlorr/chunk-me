"""Unit and API tests for 2D PCA vector projection service and endpoint."""

import math
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

import numpy as np
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.api.v1.indexes import get_indexing_service, get_projection_service
from chunk_me.core.budget import require_daily_budget
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.rate_limit import require_ip_rate_limit, require_session_rate_limit
from chunk_me.core.security import create_access_token
from chunk_me.db.models import Document, DocumentIndex
from chunk_me.schemas.projection import VectorProjectionPoint, VectorProjectionResponse
from chunk_me.services.embeddings import (
    EmbeddingServiceError,
    EmbeddingTaskType,
    MissingEmbeddingApiKeyError,
)
from chunk_me.services.index_access import IndexNotFoundError, IndexNotReadyError
from chunk_me.services.projection import (
    VectorProjectionService,
    build_projection_cache_key,
    compute_pca_2d,
    invalidate_projection_cache,
    project_query_vector,
)
from tests.conftest import FakeRedis


@dataclass
class _FakeChunkRow:
    id: UUID
    chunk_index: int
    chunk_level: str
    page_number: int | None
    section_path: str | None
    token_count: int
    content: str
    embedding: list[float] | None


class _FakeExecuteResult:
    def __init__(self, rows: list[_FakeChunkRow]) -> None:
        self._rows = rows

    def all(self) -> list[_FakeChunkRow]:
        return self._rows


class _FakeAsyncSession:
    """Minimal AsyncSession fake supporting index lookup, count, and chunk row fetches."""

    def __init__(
        self,
        *,
        index_row: DocumentIndex | None,
        rows: list[_FakeChunkRow],
        total_count: int | None = None,
    ) -> None:
        self._index_row = index_row
        self._rows = rows
        self._total_count = total_count if total_count is not None else len(rows)
        self.scalar_calls = 0
        self.execute_calls = 0

    async def scalar(self, _stmt: object) -> Any:
        self.scalar_calls += 1
        if self.scalar_calls == 1:
            return self._index_row
        return self._total_count

    async def execute(self, _stmt: object) -> _FakeExecuteResult:
        self.execute_calls += 1
        return _FakeExecuteResult(self._rows)


class _StubEmbeddingProvider:
    def __init__(
        self,
        *,
        model: str = "gemini-embedding-001",
        dimensions: int = 768,
        query_vector: list[float] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._model = model
        self._dimensions = dimensions
        self._query_vector = query_vector
        self._error = error
        self.queries_seen: list[str] = []

    @property
    def model_name(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dimensions

    async def embed_texts(
        self,
        texts: Sequence[str],
        *,
        task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        _ = (texts, task_type)
        raise NotImplementedError

    async def embed_query(self, query: str) -> list[float]:
        self.queries_seen.append(query)
        if self._error is not None:
            raise self._error
        assert self._query_vector is not None
        return self._query_vector


class _StubProjectionService:
    def __init__(self, outcome: VectorProjectionResponse | Exception) -> None:
        self._outcome = outcome
        self.seen_session_id: str | None = None
        self.seen_query: str | None = None

    async def get_projection(
        self,
        _db: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        session_id: str | None = None,
        query: str | None = None,
    ) -> VectorProjectionResponse:
        _ = (document_id, index_id)
        self.seen_session_id = session_id
        self.seen_query = query
        if isinstance(self._outcome, Exception):
            raise self._outcome
        return self._outcome


async def _dummy_db() -> AsyncIterator[AsyncSession]:
    yield None  # type: ignore[misc]


def _auth_header(settings: Settings, session_id: str = "sess-123") -> dict[str, str]:
    token, _ = create_access_token(settings, role="demo", session_id=session_id)
    return {"Authorization": f"Bearer {token}"}


def _make_index(
    *,
    doc_id: UUID,
    index_id: UUID,
    strategy: str = "recursive",
    status: str = "ready",
    embedding_provider: str = "gemini",
) -> DocumentIndex:
    return DocumentIndex(
        id=index_id,
        document_id=doc_id,
        config_hash="abc123",
        strategy=strategy,
        config={"strategy": strategy, "embedding_provider": embedding_provider},
        status=status,
        total_chunks=0,
        embedded_chunks=0,
    )


def _make_rows(vectors: list[list[float]], *, level: str = "standard") -> list[_FakeChunkRow]:
    return [
        _FakeChunkRow(
            id=uuid4(),
            chunk_index=i,
            chunk_level=level,
            page_number=i + 1,
            section_path=f"Section {i + 1}",
            token_count=42 + i,
            content=f"Sample   chunk   content   number {i}\nwith whitespace.",
            embedding=vec,
        )
        for i, vec in enumerate(vectors)
    ]


def test_compute_pca_2d_deterministic_and_recovers_variance() -> None:
    """PCA SVD is deterministic, stays in [-1, 1], and captures ~100% variance for 2D plane data."""
    rng = np.random.default_rng(7)
    raw_2d = np.array(
        [
            [-4.0, -1.0],
            [-2.0, 2.5],
            [0.0, -2.0],
            [2.0, 1.5],
            [4.0, -0.5],
        ],
        dtype=np.float64,
    )
    basis_matrix = rng.normal(size=(2, 768))
    vectors = (raw_2d @ basis_matrix).tolist()

    first = compute_pca_2d(vectors)
    second = compute_pca_2d(vectors)

    assert first == second
    assert len(first.coords) == 5
    for x, y in first.coords:
        assert -1.0 <= x <= 1.0
        assert -1.0 <= y <= 1.0
        assert math.isfinite(x) and math.isfinite(y)
    assert sum(first.explained_variance_ratio) == pytest.approx(1.0, abs=1e-3)

    # Exact chunk vector must project back to its exact (x, y) coordinates.
    qx, qy = project_query_vector(
        vectors[2],
        mean=first.mean,
        components_2=first.components_2,
        scale=first.scale,
    )
    assert qx == pytest.approx(first.coords[2][0], abs=1e-5)
    assert qy == pytest.approx(first.coords[2][1], abs=1e-5)


def test_compute_pca_2d_edge_cases() -> None:
    """PCA handles 0, 1, 2 (rank-1), and identical zero-variance vectors without NaN or errors."""
    empty = compute_pca_2d([])
    assert empty.coords == []
    assert empty.explained_variance_ratio == (0.0, 0.0)

    single = compute_pca_2d([[1.0, 2.0, 3.0]])
    assert single.coords == [(0.0, 0.0)]
    assert single.components_2 == []
    assert single.explained_variance_ratio == (0.0, 0.0)

    pair = compute_pca_2d([[0.0, 0.0, 0.0], [2.0, 0.0, 0.0]])
    assert len(pair.coords) == 2
    assert len(pair.components_2) == 2
    assert pair.coords[0][1] == 0.0 and pair.coords[1][1] == 0.0
    assert pair.explained_variance_ratio == (1.0, 0.0)

    identical = compute_pca_2d([[0.5, -0.5, 0.5]] * 4)
    assert identical.coords == [(0.0, 0.0)] * 4
    assert identical.scale == 1.0
    assert identical.explained_variance_ratio == (0.0, 0.0)

    one_d = compute_pca_2d([[1.0], [3.0]])
    assert len(one_d.coords) == 2
    assert len(one_d.components_2) == 2
    assert one_d.coords[0][1] == 0.0 and one_d.coords[1][1] == 0.0
    assert one_d.explained_variance_ratio == (1.0, 0.0)

    with pytest.raises(ValueError, match="scale"):
        project_query_vector([0.0], mean=[0.0], components_2=[[1.0], [0.0]], scale=0.0)
    with pytest.raises(ValueError, match="identical length"):
        project_query_vector([0.0, 1.0], mean=[0.0], components_2=[[1.0], [0.0]], scale=1.0)


async def test_projection_service_caches_in_redis_and_projects_query() -> None:
    """First call caches basis in Redis; second call hits cache and projects query."""
    doc_id = uuid4()
    index_id = uuid4()
    vectors = [
        [1.0, 0.0, 0.0, 0.0],
        [0.0, 1.0, 0.0, 0.0],
        [-1.0, -0.5, 0.0, 0.0],
    ]
    rows = _make_rows(vectors)
    index_row = _make_index(doc_id=doc_id, index_id=index_id)
    fake_redis = FakeRedis(healthy=True)
    provider = _StubEmbeddingProvider(dimensions=4, query_vector=vectors[1])

    service = VectorProjectionService(
        embedding_provider=provider,
        redis_client=cast(Redis, fake_redis),
    )

    db1 = _FakeAsyncSession(index_row=index_row, rows=rows)
    res1 = await service.get_projection(
        cast(AsyncSession, db1),
        document_id=doc_id,
        index_id=index_id,
        session_id="sess-1",
    )
    assert res1.cached is False
    assert res1.projected_chunks == 3
    assert res1.total_embedded_chunks == 3
    assert res1.truncated is False
    assert res1.points[0].snippet == "Sample chunk content number 0 with whitespace."
    assert db1.execute_calls == 1
    assert build_projection_cache_key(index_id) in fake_redis.kv

    db2 = _FakeAsyncSession(index_row=index_row, rows=rows)
    res2 = await service.get_projection(
        cast(AsyncSession, db2),
        document_id=doc_id,
        index_id=index_id,
        session_id="sess-1",
        query="second chunk",
    )
    assert res2.cached is True
    assert db2.execute_calls == 0
    assert provider.queries_seen == ["second chunk"]
    assert res2.query_point is not None
    assert res2.query_point.x == pytest.approx(res2.points[1].x, abs=1e-5)
    assert res2.query_point.y == pytest.approx(res2.points[1].y, abs=1e-5)

    await invalidate_projection_cache(cast(Redis, fake_redis), index_id)
    assert build_projection_cache_key(index_id) not in fake_redis.kv


async def test_projection_service_selects_index_provider_and_degrades_gracefully() -> None:
    """Service routes query embeddings to index provider and warns cleanly on missing API key."""
    doc_id = uuid4()
    index_id = uuid4()
    vectors = [
        [1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
        [-1.0, -1.0, 0.0],
    ]
    rows = _make_rows(vectors, level="child")
    index_row = _make_index(
        doc_id=doc_id,
        index_id=index_id,
        strategy="parent_child",
        embedding_provider="openrouter",
    )
    gemini = _StubEmbeddingProvider(model="gemini", dimensions=3, query_vector=vectors[0])
    openrouter = _StubEmbeddingProvider(
        model="openrouter",
        dimensions=3,
        error=MissingEmbeddingApiKeyError("OPENROUTER_API_KEY missing"),
    )

    service = VectorProjectionService(
        embedding_provider=gemini,
        embedding_providers={"gemini": gemini, "openrouter": openrouter},
        redis_client=None,
    )
    db = _FakeAsyncSession(index_row=index_row, rows=rows, total_count=1250)
    res = await service.get_projection(
        cast(AsyncSession, db),
        document_id=doc_id,
        index_id=index_id,
        query="table lookup",
    )

    assert gemini.queries_seen == []
    assert openrouter.queries_seen == ["table lookup"]
    assert res.query_point is None
    assert res.query_warning is not None
    assert res.truncated is True
    assert res.total_embedded_chunks == 1250
    assert res.projected_chunks == 3


async def test_projection_service_fails_open_when_redis_unavailable() -> None:
    """Unhealthy Redis never blocks projection computation from PostgreSQL."""
    doc_id = uuid4()
    index_id = uuid4()
    rows = _make_rows([[1.0, 0.0], [0.0, 1.0]])
    index_row = _make_index(doc_id=doc_id, index_id=index_id)
    unhealthy = FakeRedis(healthy=False)
    service = VectorProjectionService(
        embedding_provider=_StubEmbeddingProvider(dimensions=2),
        redis_client=cast(Redis, unhealthy),
    )

    res = await service.get_projection(
        cast(AsyncSession, _FakeAsyncSession(index_row=index_row, rows=rows)),
        document_id=doc_id,
        index_id=index_id,
    )
    assert res.cached is False
    assert res.projected_chunks == 2


async def test_projection_endpoint_auth_validation_and_error_mapping(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """GET projection endpoint enforces JWT, validates query length, and maps 404/409/200."""
    doc_id = uuid4()
    idx_id = uuid4()
    headers = _auth_header(test_settings, session_id="sess-proj")
    url = f"/api/v1/documents/{doc_id}/indexes/{idx_id}/projection"

    test_app.dependency_overrides[get_db_session] = _dummy_db
    test_app.dependency_overrides[get_projection_service] = lambda: _StubProjectionService(
        IndexNotFoundError("missing")
    )
    try:
        r401 = await async_client.get(url)
        assert r401.status_code == 401

        r422 = await async_client.get(url, headers=headers, params={"query": "x" * 4001})
        assert r422.status_code == 422

        r404 = await async_client.get(url, headers=headers)
        assert r404.status_code == 404

        test_app.dependency_overrides[get_projection_service] = lambda: _StubProjectionService(
            IndexNotReadyError("pending")
        )
        r409 = await async_client.get(url, headers=headers)
        assert r409.status_code == 409

        canned = VectorProjectionResponse(
            document_id=doc_id,
            index_id=idx_id,
            strategy="recursive",
            total_embedded_chunks=1,
            projected_chunks=1,
            truncated=False,
            explained_variance_ratio=(0.0, 0.0),
            points=[
                VectorProjectionPoint(
                    chunk_id=uuid4(),
                    chunk_index=0,
                    chunk_level="standard",
                    x=0.0,
                    y=0.0,
                    page_number=1,
                    section_path="Intro",
                    token_count=20,
                    snippet="Hello",
                )
            ],
            cached=True,
        )
        stub = _StubProjectionService(canned)
        test_app.dependency_overrides[get_projection_service] = lambda: stub

        r200 = await async_client.get(url, headers=headers, params={"query": "hybrid search"})
        assert r200.status_code == 200
        assert stub.seen_session_id == "sess-proj"
        assert stub.seen_query == "hybrid search"
        parsed = VectorProjectionResponse.model_validate(r200.json())
        assert parsed.cached is True
        assert parsed.projected_chunks == 1
    finally:
        test_app.dependency_overrides.clear()


@pytest.mark.parametrize("chunk_count", [0, 1])
async def test_projection_service_warns_for_too_few_chunks_without_embedding_query(
    chunk_count: int,
) -> None:
    """Indexes with 0 or 1 embedded chunks return query_warning without calling embed_query."""
    doc_id = uuid4()
    index_id = uuid4()
    rows = _make_rows([[1.0, 0.0, 0.0]] * chunk_count)
    index_row = _make_index(doc_id=doc_id, index_id=index_id)
    provider = _StubEmbeddingProvider(dimensions=3, query_vector=[1.0, 0.0, 0.0])
    service = VectorProjectionService(embedding_provider=provider, redis_client=None)

    res = await service.get_projection(
        cast(AsyncSession, _FakeAsyncSession(index_row=index_row, rows=rows)),
        document_id=doc_id,
        index_id=index_id,
        query="does this embed?",
    )
    assert res.projected_chunks == chunk_count
    assert res.query_point is None
    assert res.query_warning is not None
    assert "At least 2" in res.query_warning
    assert provider.queries_seen == []


async def test_projection_service_handles_embed_error_and_corrupt_redis_cache() -> None:
    """Corrupt Redis cache falls back to DB; EmbeddingServiceError returns sanitized warning."""
    doc_id = uuid4()
    index_id = uuid4()
    rows = _make_rows([[1.0, 0.0], [0.0, 1.0], [-1.0, 0.0]])
    index_row = _make_index(doc_id=doc_id, index_id=index_id)
    fake_redis = FakeRedis(healthy=True)
    cache_key = build_projection_cache_key(index_id)
    fake_redis.kv[cache_key] = "{not-valid-json"

    provider = _StubEmbeddingProvider(
        dimensions=2,
        error=EmbeddingServiceError("Daily global AI budget cap reached."),
    )
    service = VectorProjectionService(
        embedding_provider=provider,
        redis_client=cast(Redis, fake_redis),
    )

    db = _FakeAsyncSession(index_row=index_row, rows=rows)
    res = await service.get_projection(
        cast(AsyncSession, db),
        document_id=doc_id,
        index_id=index_id,
        query="budget test",
    )
    assert res.cached is False
    assert db.execute_calls == 1
    assert res.projected_chunks == 3
    assert res.query_point is None
    assert res.query_warning is not None


@pytest.mark.parametrize(
    "exc",
    [
        TimeoutError("upstream timed out"),
        ConnectionError("connection reset by peer"),
        RuntimeError("503 backend unavailable"),
    ],
)
async def test_projection_service_degrades_on_raw_provider_errors(exc: Exception) -> None:
    """Raw SDK/network exceptions from embed_query degrade to query_warning instead of 500."""
    doc_id = uuid4()
    index_id = uuid4()
    rows = _make_rows([[1.0, 0.0], [0.0, 1.0], [-1.0, 0.0]])
    index_row = _make_index(doc_id=doc_id, index_id=index_id)
    provider = _StubEmbeddingProvider(dimensions=2, error=exc)
    service = VectorProjectionService(embedding_provider=provider, redis_client=None)

    res = await service.get_projection(
        cast(AsyncSession, _FakeAsyncSession(index_row=index_row, rows=rows)),
        document_id=doc_id,
        index_id=index_id,
        query="network flake",
    )
    assert res.projected_chunks == 3
    assert res.query_point is None
    assert res.query_warning is not None


async def test_projection_service_raises_not_found_and_not_ready() -> None:
    """Service enforces missing/unauthorized index and non-ready status errors."""
    doc_id = uuid4()
    index_id = uuid4()
    service = VectorProjectionService(
        embedding_provider=_StubEmbeddingProvider(dimensions=2),
        redis_client=None,
    )

    with pytest.raises(IndexNotFoundError):
        await service.get_projection(
            cast(AsyncSession, _FakeAsyncSession(index_row=None, rows=[])),
            document_id=doc_id,
            index_id=index_id,
            session_id="sess-other",
        )

    pending_index = _make_index(doc_id=doc_id, index_id=index_id, status="pending")
    with pytest.raises(IndexNotReadyError):
        await service.get_projection(
            cast(AsyncSession, _FakeAsyncSession(index_row=pending_index, rows=[])),
            document_id=doc_id,
            index_id=index_id,
            session_id="sess-1",
        )


async def test_projection_endpoint_fails_open_when_redis_unhealthy(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
    fake_redis: FakeRedis,
) -> None:
    """Projection endpoint degrades to in-memory rate limiter when Redis is unavailable."""
    doc_id = uuid4()
    idx_id = uuid4()
    fake_redis.healthy = False
    canned = VectorProjectionResponse(
        document_id=doc_id,
        index_id=idx_id,
        strategy="recursive",
        total_embedded_chunks=0,
        projected_chunks=0,
        truncated=False,
        explained_variance_ratio=(0.0, 0.0),
        points=[],
        cached=False,
    )
    test_app.dependency_overrides[get_db_session] = _dummy_db
    test_app.dependency_overrides[get_projection_service] = lambda: _StubProjectionService(canned)
    try:
        res = await async_client.get(
            f"/api/v1/documents/{doc_id}/indexes/{idx_id}/projection",
            headers=_auth_header(test_settings, session_id="sess-redis-down"),
        )
        assert res.status_code == 200
        assert res.json()["index_id"] == str(idx_id)
    finally:
        fake_redis.healthy = True
        test_app.dependency_overrides.clear()


class _FakeMutationDb:
    def __init__(self, index_row: DocumentIndex) -> None:
        self._index_row = index_row
        self.deleted = False
        self.committed = False

    async def scalar(self, _stmt: object) -> DocumentIndex:
        return self._index_row

    async def delete(self, _obj: object) -> None:
        self.deleted = True

    async def commit(self) -> None:
        self.committed = True


class _StubIndexingService:
    async def retry_failed_index(self, _db: AsyncSession, *, index_row: DocumentIndex) -> None:
        index_row.status = "pending"

    def start_background_indexing_for_index(self, *, index_id: UUID) -> None:
        _ = index_id


async def test_delete_and_retry_index_invalidate_projection_cache(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
    fake_redis: FakeRedis,
) -> None:
    """DELETE and POST /retry on /api/v1/indexes/{id} evict proj:v1:{id} from Redis."""
    doc_id = uuid4()
    idx_id = uuid4()
    cache_key = build_projection_cache_key(idx_id)
    headers = _auth_header(test_settings, session_id="sess-owner")

    def _build_index(status: str) -> DocumentIndex:
        idx = _make_index(doc_id=doc_id, index_id=idx_id, status=status)
        idx.created_at = datetime.now(tz=UTC)
        idx.document = Document(
            id=doc_id,
            session_id="sess-owner",
            is_demo=False,
            filename="doc.md",
            content_type="text/markdown",
            byte_size=10,
            sha256="0" * 64,
            raw_text="hello",
            page_map=[],
        )
        return idx

    fake_redis.kv[cache_key] = '{"stale": true}'
    delete_db = _FakeMutationDb(_build_index("ready"))

    async def _delete_db_dep() -> AsyncIterator[AsyncSession]:
        yield cast(AsyncSession, delete_db)

    test_app.dependency_overrides[get_db_session] = _delete_db_dep
    try:
        r_del = await async_client.delete(f"/api/v1/indexes/{idx_id}", headers=headers)
        assert r_del.status_code == 204
        assert delete_db.deleted is True
        assert delete_db.committed is True
        assert cache_key not in fake_redis.kv
    finally:
        test_app.dependency_overrides.clear()

    fake_redis.kv[cache_key] = '{"stale": true}'
    retry_db = _FakeMutationDb(_build_index("failed"))

    async def _retry_db_dep() -> AsyncIterator[AsyncSession]:
        yield cast(AsyncSession, retry_db)

    async def _noop() -> None:
        return None

    test_app.dependency_overrides[get_db_session] = _retry_db_dep
    test_app.dependency_overrides[get_indexing_service] = _StubIndexingService
    test_app.dependency_overrides[require_daily_budget] = _noop
    test_app.dependency_overrides[require_session_rate_limit("index", fail_closed=True)] = _noop
    test_app.dependency_overrides[
        require_ip_rate_limit("index", limit=15, window_seconds=60, fail_closed=True)
    ] = _noop
    try:
        r_retry = await async_client.post(f"/api/v1/indexes/{idx_id}/retry", headers=headers)
        assert r_retry.status_code == 200
        assert retry_db.committed is True
        assert cache_key not in fake_redis.kv
    finally:
        test_app.dependency_overrides.clear()
