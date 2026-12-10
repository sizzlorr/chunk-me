"""Hybrid retrieval debug/inspection API endpoint."""

from typing import cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.rate_limit import require_session_rate_limit
from chunk_me.core.security import get_app_settings, get_current_session
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.retrieval import RetrieveRequest, RetrieveResponse
from chunk_me.services.embeddings import EmbeddingProvider, MissingEmbeddingApiKeyError
from chunk_me.services.reranker import Reranker
from chunk_me.services.retrieval import (
    HybridRetrievalService,
    IndexNotFoundError,
    IndexNotReadyError,
)

router = APIRouter(prefix="/documents", tags=["retrieval"])


def get_embedding_provider(request: Request) -> EmbeddingProvider:
    """Retrieve the configured ``EmbeddingProvider`` from FastAPI application state."""
    return cast(EmbeddingProvider, request.app.state.embedding_provider)


def get_reranker(request: Request) -> Reranker | None:
    """Retrieve the optional ``Reranker`` singleton from FastAPI application state."""
    return cast(Reranker | None, getattr(request.app.state, "reranker", None))


def get_retrieval_service(
    settings: Settings = Depends(get_app_settings),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider),
    reranker: Reranker | None = Depends(get_reranker),
) -> HybridRetrievalService:
    """Construct ``HybridRetrievalService`` wired with app-state dependencies."""
    return HybridRetrievalService(
        embedding_provider=embedding_provider,
        reranker=reranker,
        candidate_multiplier=settings.retrieval_candidate_multiplier,
        min_candidates=settings.retrieval_min_candidates,
    )


@router.post("/{document_id}/retrieve", response_model=RetrieveResponse)
async def retrieve_document_chunks(
    document_id: UUID,
    payload: RetrieveRequest,
    session: SessionClaims = Depends(get_current_session),
    _rate_limit: None = Depends(require_session_rate_limit("retrieve")),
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
            rrf_k=payload.rrf_k,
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
