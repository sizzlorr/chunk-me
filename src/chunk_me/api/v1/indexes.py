"""Index status polling and deletion endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from chunk_me.core.database import get_db_session
from chunk_me.core.security import get_current_session
from chunk_me.db.models import Document, DocumentIndex
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.documents import IndexJobStatus

router = APIRouter(prefix="/indexes", tags=["indexes"])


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


@router.delete("/{index_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_index(
    index_id: UUID,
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
    return Response(status_code=status.HTTP_204_NO_CONTENT)
