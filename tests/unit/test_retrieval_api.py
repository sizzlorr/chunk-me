"""Unit tests for POST /api/v1/documents/{document_id}/retrieve endpoint."""

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.api.v1.retrieval import get_retrieval_service
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.security import create_access_token
from chunk_me.schemas.retrieval import (
    RetrievalTelemetry,
    RetrievedChunk,
    RetrieveResponse,
)
from chunk_me.services.embeddings import MissingEmbeddingApiKeyError
from chunk_me.services.retrieval import IndexNotFoundError, IndexNotReadyError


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
        self.seen_kwargs = {
            "top_k": top_k,
            "use_reranker": use_reranker,
            **extra,
        }
        if isinstance(self._outcome, Exception):
            raise self._outcome
        return self._outcome


async def _dummy_db() -> AsyncIterator[AsyncSession]:
    yield None  # type: ignore[misc]


def _auth_header(settings: Settings, session_id: str = "sess-123") -> dict[str, str]:
    token, _ = create_access_token(settings, role="demo", session_id=session_id)
    return {"Authorization": f"Bearer {token}"}


async def test_retrieve_requires_auth_and_validates_payload(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """Retrieve endpoint enforces Bearer JWT auth and validates non-blank queries."""
    doc_id = uuid4()
    idx_id = uuid4()

    test_app.dependency_overrides[get_db_session] = _dummy_db
    test_app.dependency_overrides[get_retrieval_service] = lambda: _StubRetrievalService(
        outcome=IndexNotFoundError("unused")
    )
    try:
        unauth = await async_client.post(
            f"/api/v1/documents/{doc_id}/retrieve",
            json={"query": "hello", "index_id": str(idx_id)},
        )
        assert unauth.status_code == 401

        blank_query = await async_client.post(
            f"/api/v1/documents/{doc_id}/retrieve",
            headers=_auth_header(test_settings),
            json={"query": "   ", "index_id": str(idx_id)},
        )
        assert blank_query.status_code == 422
    finally:
        test_app.dependency_overrides.clear()


async def test_retrieve_maps_domain_errors_and_returns_response(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """Endpoint maps 404/409/503 errors cleanly and returns typed RetrieveResponse."""
    doc_id = uuid4()
    idx_id = uuid4()
    headers = _auth_header(test_settings, session_id="sess-xyz")
    payload = {"query": "what is hybrid search?", "index_id": str(idx_id), "top_k": 3}

    test_app.dependency_overrides[get_db_session] = _dummy_db
    test_app.dependency_overrides[get_retrieval_service] = lambda: _StubRetrievalService(
        outcome=IndexNotFoundError("unused")
    )
    try:
        test_app.dependency_overrides[get_retrieval_service] = lambda: _StubRetrievalService(
            outcome=IndexNotFoundError("not found")
        )
        r404 = await async_client.post(
            f"/api/v1/documents/{doc_id}/retrieve", headers=headers, json=payload
        )
        assert r404.status_code == 404

        test_app.dependency_overrides[get_retrieval_service] = lambda: _StubRetrievalService(
            outcome=IndexNotReadyError("pending")
        )
        r409 = await async_client.post(
            f"/api/v1/documents/{doc_id}/retrieve", headers=headers, json=payload
        )
        assert r409.status_code == 409

        test_app.dependency_overrides[get_retrieval_service] = lambda: _StubRetrievalService(
            outcome=MissingEmbeddingApiKeyError("missing key")
        )
        r503 = await async_client.post(
            f"/api/v1/documents/{doc_id}/retrieve", headers=headers, json=payload
        )
        assert r503.status_code == 503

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
        test_app.dependency_overrides[get_retrieval_service] = lambda: stub

        r200 = await async_client.post(
            f"/api/v1/documents/{doc_id}/retrieve", headers=headers, json=payload
        )
        assert r200.status_code == 200
        assert stub.seen_session_id == "sess-xyz"
        body = r200.json()
        assert body["document_id"] == str(doc_id)
        assert body["telemetry"]["reranker_enabled"] is True
        assert body["chunks"][0]["final_rank"] == 1
        assert body["chunks"][0]["raw_rank"] == 2
    finally:
        test_app.dependency_overrides.clear()


async def test_retrieve_forwards_rerank_pool_fts_mode_top_k_bounds_and_service_di(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """Retrieve route forwards rerank_pool_size & fts_mode, enforces top_k<=25, and reuses DI."""
    from types import SimpleNamespace

    from chunk_me.services.retrieval import HybridRetrievalService

    doc_id = uuid4()
    idx_id = uuid4()
    headers = _auth_header(test_settings, session_id="sess-di")
    canned = RetrieveResponse(
        document_id=doc_id,
        index_id=idx_id,
        query="q",
        chunks=[],
        telemetry=RetrievalTelemetry(
            embed_ms=1.0,
            db_search_ms=1.0,
            rerank_ms=0.0,
            total_ms=2.0,
            dense_candidates=0,
            sparse_candidates=0,
            fused_candidates=0,
            hydrated_candidates=0,
            reranker_enabled=False,
            strategy="recursive",
        ),
    )
    stub = _StubRetrievalService(outcome=canned)
    test_app.dependency_overrides[get_db_session] = _dummy_db
    test_app.dependency_overrides[get_retrieval_service] = lambda: stub
    try:
        bad_top_k = await async_client.post(
            f"/api/v1/documents/{doc_id}/retrieve",
            headers=headers,
            json={"query": "hello", "index_id": str(idx_id), "top_k": 26},
        )
        assert bad_top_k.status_code == 422

        ok_resp = await async_client.post(
            f"/api/v1/documents/{doc_id}/retrieve",
            headers=headers,
            json={
                "query": "hello",
                "index_id": str(idx_id),
                "top_k": 25,
                "fts_mode": "strict_only",
                "rerank_pool_size": 45,
                "parent_score_aggregation": "rrf_bonus",
            },
        )
        assert ok_resp.status_code == 200
        assert stub.seen_kwargs["top_k"] == 25
        assert stub.seen_kwargs["fts_mode"] == "strict_only"
        assert stub.seen_kwargs["rerank_pool_size"] == 45
        assert stub.seen_kwargs["parent_score_aggregation"] == "rrf_bonus"
    finally:
        test_app.dependency_overrides.clear()

    # Verify get_retrieval_service reuses app.state.retrieval_service or wires Settings fallback
    dummy_embedder = SimpleNamespace(model_name="dummy", dimensions=768)
    state_service = HybridRetrievalService(
        embedding_provider=dummy_embedder,
    )
    req_with_state = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(retrieval_service=state_service))
    )
    assert (
        get_retrieval_service(
            req_with_state,  # type: ignore[arg-type]
            test_settings,
        )
        is state_service
    )

    custom_settings = Settings(
        app_env="test",
        retrieval_rerank_pool_multiplier=6,
        retrieval_min_rerank_pool=35,
    )
    req_fallback = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(embedding_provider=dummy_embedder))
    )
    fallback_service = get_retrieval_service(
        req_fallback,  # type: ignore[arg-type]
        custom_settings,
    )
    assert fallback_service._rerank_pool_multiplier == 6
    assert fallback_service._min_rerank_pool == 35
