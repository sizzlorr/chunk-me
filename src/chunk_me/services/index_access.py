"""Shared session-scoped ready-index lookup and embedding-provider routing helpers."""

from collections.abc import Mapping
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.db.models import Document, DocumentIndex
from chunk_me.services.embeddings import EmbeddingProvider, EmbeddingServiceError


class IndexNotFoundError(LookupError):
    """Raised when the target document/index does not exist or is outside session scope."""


class IndexNotReadyError(RuntimeError):
    """Raised when an operation targets an index whose status is not ``ready``."""


async def load_authorized_ready_index(
    session: AsyncSession,
    *,
    document_id: UUID,
    index_id: UUID,
    session_id: str | None,
    operation: str = "retrieval",
) -> DocumentIndex:
    """Verify demo/session access to ``(document_id, index_id)`` and require ``status='ready'``."""
    stmt = (
        select(DocumentIndex)
        .join(Document, DocumentIndex.document_id == Document.id)
        .where(
            DocumentIndex.id == index_id,
            DocumentIndex.document_id == document_id,
        )
    )
    if session_id is not None:
        stmt = stmt.where(Document.is_demo.is_(True) | (Document.session_id == session_id))
    index_row = await session.scalar(stmt)
    if index_row is None:
        raise IndexNotFoundError(f"Index {index_id} for document {document_id} was not found.")
    if index_row.status != "ready":
        raise IndexNotReadyError(
            f"Index {index_id} is not ready for {operation} (status={index_row.status})."
        )
    return index_row


def resolve_embedding_provider_for_index(
    index_row: DocumentIndex,
    embedding_providers: Mapping[str, EmbeddingProvider],
) -> EmbeddingProvider:
    """Resolve the configured ``EmbeddingProvider`` for ``index_row`` (default ``gemini``)."""
    raw_provider = (
        index_row.config.get("embedding_provider", "gemini")
        if isinstance(index_row.config, Mapping)
        else "gemini"
    )
    provider_name = str(raw_provider or "gemini")
    provider = embedding_providers.get(provider_name)
    if provider is None:
        raise EmbeddingServiceError(f"Embedding provider '{provider_name}' is not configured.")
    return provider
