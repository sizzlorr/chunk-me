"""Unit tests for POST /api/v1/documents/{document_id}/retrieve endpoint."""

from collections.abc import AsyncIterator, Callable
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.api.v1.retrieval import get_retrieval_service
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.schemas.retrieval import RetrievalTelemetry, RetrievedChunk, RetrieveResponse
from chunk_me.services.embeddings import MissingEmbeddingApiKeyError
from chunk_me.services.retrieval import (
    HybridRetrievalService,
    IndexNotFoundError,
    IndexNotReadyError,
)
from tests.unit.reranker_fixtures import DummyEmbeddingProvider


class _StubRetrievalService:
    """Stub retrieval service returning canned responses or raising domain errors."""

    def __init__(self, *, outcome: RetrieveResponse | Exception) -> None:
        self._outcome = outcome
        self.seen_session_id: str | None = None
        self.seen_kwargs: dict[str, object] = {}

    async def retrieve(
        self,
        _session: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        query: str,
        top_k: int = 5,
        use_reranker: bool = True,
        rrf_k: int = 60,
        session_id: str | None = None,
        **extra: object,
    ) -> RetrieveResponse:
        _ = (document_id, index_id, query, rrf_k)
        self.seen_session_id = session_id
        self.seen_kwargs = {"top_k": top_k, "use_reranker": use_reranker, **extra}
        if isinstance(self._outcome, Exception):
            raise self._outcome
        return self._outcome


async def _dummy_db() -> AsyncIterator[AsyncSession]:
    yield None  # type: ignore[misc]


def _empty_response(doc_id: UUID, idx_id: UUID, **telemetry_overrides: Any) -> RetrieveResponse:
    telemetry: dict[str, Any] = {
        "embed_ms": 1.0,
        "db_search_ms": 1.0,
        "rerank_ms": 0.0,
        "total_ms": 2.0,
        "dense_candidates": 0,
        "sparse_candidates": 0,
        "fused_candidates": 0,
        "hydrated_candidates": 0,
        "reranker_enabled": False,
        "strategy": "recursive",
    }
    telemetry.update(telemetry_overrides)
    return RetrieveResponse(
        document_id=doc_id,
        index_id=idx_id,
        query="q",
        chunks=[],
        telemetry=RetrievalTelemetry(**telemetry),
    )


async def test_retrieve_requires_auth_and_validates_payload(
    test_app: FastAPI,
    async_client: AsyncClient,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Retrieve endpoint enforces Bearer JWT auth and validates non-blank queries."""
    doc_id = uuid4()
    idx_id = uuid4()
    test_app.dependency_overrides[get_db_session] = _dummy_db
    test_app.dependency_overrides[get_retrieval_service] = lambda: _StubRetrievalService(
        outcome=IndexNotFoundError("unused")
    )
    try:
        assert (
            await async_client.post(
                f"/api/v1/documents/{doc_id}/retrieve",
                json={"query": "hello", "index_id": str(idx_id)},
            )
        ).status_code == 401
        assert (
            await async_client.post(
                f"/api/v1/documents/{doc_id}/retrieve",
                headers=auth_headers(session_id="sess-123"),
                json={"query": "   ", "index_id": str(idx_id)},
            )
        ).status_code == 422
    finally:
        test_app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("exc", "expected_status"),
    [
        (IndexNotFoundError("not found"), 404),
        (IndexNotReadyError("pending"), 409),
        (MissingEmbeddingApiKeyError("missing key"), 503),
    ],
)
async def test_retrieve_maps_domain_errors(
    test_app: FastAPI,
    async_client: AsyncClient,
    auth_headers: Callable[..., dict[str, str]],
    exc: Exception,
    expected_status: int,
) -> None:
    doc_id = uuid4()
    idx_id = uuid4()
    test_app.dependency_overrides[get_db_session] = _dummy_db
    test_app.dependency_overrides[get_retrieval_service] = lambda: _StubRetrievalService(
        outcome=exc
    )
    try:
        resp = await async_client.post(
            f"/api/v1/documents/{doc_id}/retrieve",
            headers=auth_headers(session_id="sess-xyz"),
            json={"query": "what is hybrid search?", "index_id": str(idx_id), "top_k": 3},
        )
        assert resp.status_code == expected_status
    finally:
        test_app.dependency_overrides.clear()


async def test_retrieve_returns_response_and_forwards_options_and_di(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
    auth_headers: Callable[..., dict[str, str]],
) -> None:
    """Endpoint returns RetrieveResponse, forwards fields, enforces top_k<=25, reuses DI."""
    doc_id = uuid4()
    idx_id = uuid4()
    headers = auth_headers(session_id="sess-xyz")
    canned = RetrieveResponse(
        document_id=doc_id,
        index_id=idx_id,
        query="what is hybrid search?",
        chunks=[
            RetrievedChunk(
                chunk_id=uuid4(),
                source_chunk_id=uuid4(),
                chunk_level="standard",
                chunk_index=0,
                content="Hybrid search combines pgvector and FTS via RRF.",
                token_count=10,
                page_number=1,
                dense_score=0.91,
                sparse_score=0.42,
                rrf_score=0.032,
                rerank_score=0.98,
                raw_rank=2,
                final_rank=1,
            )
        ],
        telemetry=RetrievalTelemetry(
            embed_ms=4.5,
            db_search_ms=6.2,
            rerank_ms=11.1,
            total_ms=22.0,
            dense_candidates=10,
            sparse_candidates=4,
            fused_candidates=11,
            hydrated_candidates=11,
            reranker_enabled=True,
            strategy="recursive",
        ),
    )
    stub = _StubRetrievalService(outcome=canned)
    test_app.dependency_overrides[get_db_session] = _dummy_db
    test_app.dependency_overrides[get_retrieval_service] = lambda: stub
    try:
        r200 = await async_client.post(
            f"/api/v1/documents/{doc_id}/retrieve",
            headers=headers,
            json={
                "query": "what is hybrid search?",
                "index_id": str(idx_id),
                "top_k": 25,
                "fts_mode": "strict_only",
                "rerank_pool_size": 45,
                "parent_score_aggregation": "rrf_bonus",
            },
        )
        assert r200.status_code == 200
        assert stub.seen_session_id == "sess-xyz"
        assert stub.seen_kwargs["top_k"] == 25
        assert stub.seen_kwargs["fts_mode"] == "strict_only"
        assert stub.seen_kwargs["rerank_pool_size"] == 45
        assert stub.seen_kwargs["parent_score_aggregation"] == "rrf_bonus"
        body = r200.json()
        assert body["document_id"] == str(doc_id)
        assert body["telemetry"]["reranker_enabled"] is True
        assert body["chunks"][0]["final_rank"] == 1
        assert body["chunks"][0]["raw_rank"] == 2

        assert (
            await async_client.post(
                f"/api/v1/documents/{doc_id}/retrieve",
                headers=headers,
                json={"query": "hello", "index_id": str(idx_id), "top_k": 26},
            )
        ).status_code == 422
    finally:
        test_app.dependency_overrides.clear()

    dummy_embedder = DummyEmbeddingProvider()
    state_service = HybridRetrievalService(embedding_provider=dummy_embedder)
    req_with_state = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(retrieval_service=state_service))
    )
    assert get_retrieval_service(req_with_state, test_settings) is state_service  # type: ignore[arg-type]

    custom_settings = Settings(
        app_env="test",
        retrieval_rerank_pool_multiplier=6,
        retrieval_min_rerank_pool=35,
    )
    req_fallback = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(embedding_provider=dummy_embedder))
    )
    fallback_service = get_retrieval_service(req_fallback, custom_settings)  # type: ignore[arg-type]
    assert fallback_service._rerank_pool_multiplier == 6
    assert fallback_service._min_rerank_pool == 35


@pytest.mark.parametrize(
    ("extra_payload", "expected_status", "expected_key", "expected_val"),
    [
        ({"reranker_model": "rank_zephyr_7b_v1_full"}, 422, None, None),
        (
            {"reranker_model": "ce-esci-MiniLM-L12-v2"},
            200,
            "reranker_model",
            "ce-esci-MiniLM-L12-v2",
        ),
        ({"reranker_model": "llm_listwise"}, 200, "reranker_model", "llm_listwise"),
        (
            {"reranker_model": "llm_listwise", "llm_reranker_model": "not-in-catalog/model"},
            422,
            None,
            None,
        ),
        (
            {"reranker_model": "llm_listwise", "llm_reranker_model": "qwen/qwen3.7-flash"},
            200,
            "llm_reranker_model",
            "qwen/qwen3.7-flash",
        ),
    ],
)
async def test_retrieve_validates_and_forwards_reranker_models(
    test_app: FastAPI,
    async_client: AsyncClient,
    auth_headers: Callable[..., dict[str, str]],
    extra_payload: dict[str, str],
    expected_status: int,
    expected_key: str | None,
    expected_val: str | None,
) -> None:
    """POST /retrieve validates allowlisted ONNX/LLM reranker IDs and forwards them."""
    doc_id = uuid4()
    idx_id = uuid4()
    stub = _StubRetrievalService(
        outcome=_empty_response(
            doc_id,
            idx_id,
            reranker_model=extra_payload.get("reranker_model"),
            llm_reranker_model=extra_payload.get("llm_reranker_model"),
        )
    )
    test_app.dependency_overrides[get_db_session] = _dummy_db
    test_app.dependency_overrides[get_retrieval_service] = lambda: stub
    try:
        resp = await async_client.post(
            f"/api/v1/documents/{doc_id}/retrieve",
            headers=auth_headers(session_id="sess-ret"),
            json={"query": "test", "index_id": str(idx_id), **extra_payload},
        )
        assert resp.status_code == expected_status
        if expected_key is not None:
            assert resp.json()["telemetry"][expected_key] == expected_val
            assert stub.seen_kwargs[expected_key] == expected_val
    finally:
        test_app.dependency_overrides.clear()
