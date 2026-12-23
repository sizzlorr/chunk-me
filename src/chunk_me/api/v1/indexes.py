"""Index status polling, 2D vector projection, retry, and deletion endpoints."""

from collections.abc import Mapping
from typing import cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from chunk_me.core.budget import require_daily_budget
from chunk_me.core.database import get_db_session
from chunk_me.core.rate_limit import require_ip_rate_limit, require_session_rate_limit
from chunk_me.core.security import get_current_session
from chunk_me.db.models import Document, DocumentIndex
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.documents import IndexJobStatus, UpdateIndexRequest
from chunk_me.schemas.projection import VectorProjectionResponse
from chunk_me.services.embeddings import EmbeddingProvider
from chunk_me.services.indexing import (
    DemoDocumentReadOnlyError,
    IndexingService,
    IndexNotFoundError,
    rename_index,
)
from chunk_me.services.projection import (
    VectorProjectionService,
    invalidate_projection_cache,
)
from chunk_me.services.retrieval import (
    IndexNotFoundError as RetrievalIndexNotFoundError,
)
from chunk_me.services.retrieval import (
    IndexNotReadyError as RetrievalIndexNotReadyError,
)

router = APIRouter(prefix="/indexes", tags=["indexes"])
documents_router = APIRouter(prefix="/documents", tags=["indexes"])


def get_indexing_service(request: Request) -> IndexingService:
    """Retrieve the ``IndexingService`` singleton from FastAPI application state."""
    return cast(IndexingService, request.app.state.indexing_service)


def get_projection_service(request: Request) -> VectorProjectionService:
    """Return the app-state ``VectorProjectionService`` or construct a fallback instance."""
    existing = getattr(request.app.state, "projection_service", None)
    if isinstance(existing, VectorProjectionService):
        return existing
    embedding_provider = cast(EmbeddingProvider, request.app.state.embedding_provider)
    embedding_providers = cast(
        Mapping[str, EmbeddingProvider] | None,
        getattr(request.app.state, "embedding_providers", None),
    )
    redis_client = cast(Redis | None, getattr(request.app.state, "redis_client", None))
    return VectorProjectionService(
        embedding_provider=embedding_provider,
        embedding_providers=embedding_providers,
        redis_client=redis_client,
    )


@router.get("/{index_id}", response_model=IndexJobStatus)
async def get_index_status(
    index_id: UUID,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> IndexJobStatus:
    """Return status and chunk embedding progress for an accessible ``DocumentIndex``."""
    stmt = (
        select(DocumentIndex)
        .join(Document, DocumentIndex.document_id == Document.id)
        .where(
            DocumentIndex.id == index_id,
            Document.is_demo.is_(True) | (Document.session_id == session.session_id),
        )
    )
    index_row = await db.scalar(stmt)
    if index_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Index {index_id} was not found.",
        )
    return IndexJobStatus.model_validate(index_row)


@router.patch("/{index_id}", response_model=IndexJobStatus)
async def update_index(
    index_id: UUID,
    payload: UpdateIndexRequest,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> IndexJobStatus:
    """Rename a chunking strategy index on a non-demo document."""
    try:
        index_row = await rename_index(
            db,
            index_id=index_id,
            session_id=session.session_id,
            name=payload.name,
            update_name="name" in payload.model_fields_set,
        )
    except IndexNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DemoDocumentReadOnlyError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return IndexJobStatus.model_validate(index_row)


@router.delete("/{index_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_index(
    index_id: UUID,
    request: Request,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    """Delete an individual chunking strategy index from a user-uploaded document."""
    stmt = (
        select(DocumentIndex)
        .options(selectinload(DocumentIndex.document))
        .join(Document, DocumentIndex.document_id == Document.id)
        .where(
            DocumentIndex.id == index_id,
            Document.is_demo.is_(True) | (Document.session_id == session.session_id),
        )
    )
    index_row = await db.scalar(stmt)
    if index_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Index {index_id} was not found.",
        )
    if index_row.document.is_demo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo documents are read-only and their indexes cannot be deleted.",
        )
    if index_row.status in {"pending", "running"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot delete an index while it is queued or running.",
        )
    await db.delete(index_row)
    await db.commit()
    await invalidate_projection_cache(
        cast(Redis | None, getattr(request.app.state, "redis_client", None)),
        index_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{index_id}/retry", response_model=IndexJobStatus)
async def retry_failed_index(
    index_id: UUID,
    request: Request,
    session: SessionClaims = Depends(get_current_session),
    _rate_limit: None = Depends(require_session_rate_limit("index", fail_closed=True)),
    _ip_rate_limit: None = Depends(
        require_ip_rate_limit("index", limit=15, window_seconds=60, fail_closed=True)
    ),
    _budget: None = Depends(require_daily_budget),
    db: AsyncSession = Depends(get_db_session),
    indexing_service: IndexingService = Depends(get_indexing_service),
) -> IndexJobStatus:
    """Re-queue a ``failed`` chunking strategy index on a user-uploaded document."""
    stmt = (
        select(DocumentIndex)
        .options(selectinload(DocumentIndex.document))
        .join(Document, DocumentIndex.document_id == Document.id)
        .where(
            DocumentIndex.id == index_id,
            Document.is_demo.is_(True) | (Document.session_id == session.session_id),
        )
    )
    index_row = await db.scalar(stmt)
    if index_row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Index {index_id} was not found.",
        )
    if index_row.document.is_demo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo documents are read-only and their indexes cannot be retried.",
        )
    if index_row.status != "failed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Only failed indexes can be retried (status={index_row.status}).",
        )

    await indexing_service.retry_failed_index(db, index_row=index_row)
    await db.commit()
    await invalidate_projection_cache(
        cast(Redis | None, getattr(request.app.state, "redis_client", None)),
        index_id,
    )
    indexing_service.start_background_indexing_for_index(index_id=index_row.id)
    return IndexJobStatus.model_validate(index_row)


@documents_router.get(
    "/{document_id}/indexes/{index_id}/projection",
    response_model=VectorProjectionResponse,
)
async def get_index_projection(
    document_id: UUID,
    index_id: UUID,
    query: str | None = Query(default=None, max_length=4000),
    session: SessionClaims = Depends(get_current_session),
    _rate_limit: None = Depends(require_session_rate_limit("projection", fail_closed=True)),
    _ip_rate_limit: None = Depends(
        require_ip_rate_limit("projection", limit=30, window_seconds=60, fail_closed=True)
    ),
    db: AsyncSession = Depends(get_db_session),
    projection_service: VectorProjectionService = Depends(get_projection_service),
) -> VectorProjectionResponse:
    """Return 2D PCA projected chunk embeddings and optional projected query vector."""
    try:
        return await projection_service.get_projection(
            db,
            document_id=document_id,
            index_id=index_id,
            session_id=session.session_id,
            query=query,
        )
    except RetrievalIndexNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except RetrievalIndexNotReadyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
