"""Index status polling endpoint."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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
