"""Hybrid retrieval debug/inspection API endpoint."""

from collections.abc import Mapping
from typing import cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.budget import require_daily_budget
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.rate_limit import require_ip_rate_limit, require_session_rate_limit
from chunk_me.core.security import get_app_settings, get_current_session
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.retrieval import RetrieveRequest, RetrieveResponse
from chunk_me.services.embeddings import EmbeddingProvider, MissingEmbeddingApiKeyError
from chunk_me.services.reranker import Reranker, RerankerRegistry
from chunk_me.services.retrieval import (
    HybridRetrievalService,
    IndexNotFoundError,
    IndexNotReadyError,
)

router = APIRouter(prefix="/documents", tags=["retrieval"])


def get_embedding_provider(request: Request) -> EmbeddingProvider:
    """Retrieve the configured ``EmbeddingProvider`` from FastAPI application state."""
    return cast(EmbeddingProvider, request.app.state.embedding_provider)


def get_embedding_providers(request: Request) -> Mapping[str, EmbeddingProvider] | None:
    """Retrieve the map of configured ``EmbeddingProvider`` instances from app state."""
    return cast(
        Mapping[str, EmbeddingProvider] | None,
        getattr(request.app.state, "embedding_providers", None),
    )


def get_reranker(request: Request) -> Reranker | None:
    """Retrieve the optional ``Reranker`` singleton from FastAPI application state."""
    return cast(Reranker | None, getattr(request.app.state, "reranker", None))


def get_reranker_registry(request: Request) -> RerankerRegistry | None:
    """Retrieve the optional ``RerankerRegistry`` singleton from FastAPI application state."""
    return cast(RerankerRegistry | None, getattr(request.app.state, "reranker_registry", None))


def get_retrieval_service(
    request: Request,
    settings: Settings = Depends(get_app_settings),
) -> HybridRetrievalService:
    """Return the app-state ``HybridRetrievalService`` or construct a fallback instance."""
    existing = getattr(request.app.state, "retrieval_service", None)
    if isinstance(existing, HybridRetrievalService):
        return existing
    return HybridRetrievalService(
        embedding_provider=get_embedding_provider(request),
        embedding_providers=get_embedding_providers(request),
        reranker=get_reranker(request),
        reranker_registry=get_reranker_registry(request),
        candidate_multiplier=settings.retrieval_candidate_multiplier,
        min_candidates=settings.retrieval_min_candidates,
        rerank_pool_multiplier=settings.retrieval_rerank_pool_multiplier,
        min_rerank_pool=settings.retrieval_min_rerank_pool,
        rerank_timeout_seconds=settings.flashrank_timeout_seconds,
    )


@router.post("/{document_id}/retrieve", response_model=RetrieveResponse)
async def retrieve_document_chunks(
    document_id: UUID,
    payload: RetrieveRequest,
    session: SessionClaims = Depends(get_current_session),
    _rate_limit: None = Depends(require_session_rate_limit("retrieve", fail_closed=True)),
    _ip_rate_limit: None = Depends(require_ip_rate_limit("retrieve", fail_closed=True)),
    _budget: None = Depends(require_daily_budget),
    db: AsyncSession = Depends(get_db_session),
    retrieval_service: HybridRetrievalService = Depends(get_retrieval_service),
) -> RetrieveResponse:
    """Execute hybrid RRF retrieval, parent hydration, and optional FlashRank reranking."""
    try:
        return await retrieval_service.retrieve(
            db,
            document_id=document_id,
            index_id=payload.index_id,
            query=payload.query,
            top_k=payload.top_k,
            use_reranker=payload.use_reranker,
            reranker_model=payload.reranker_model,
            llm_reranker_model=payload.llm_reranker_model,
            rrf_k=payload.rrf_k,
            retrieval_mode=payload.retrieval_mode,
            dense_weight=payload.dense_weight,
            sparse_weight=payload.sparse_weight,
            hydrate_parents=payload.hydrate_parents,
            rerank_target=payload.rerank_target,
            parent_score_aggregation=payload.parent_score_aggregation,
            fts_mode=payload.fts_mode,
            fts_length_norm=payload.fts_length_norm,
            candidate_multiplier=payload.candidate_multiplier,
            min_candidates=payload.min_candidates,
            rerank_pool_size=payload.rerank_pool_size,
            max_context_tokens=payload.max_context_tokens,
            session_id=session.session_id,
        )
    except IndexNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except IndexNotReadyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except MissingEmbeddingApiKeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
