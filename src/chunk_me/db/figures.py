"""Shared async database helpers for persisted PDF ``DocumentFigure`` rows."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.db.models import Document, DocumentFigure
from chunk_me.schemas.documents import FigureDraft


async def persist_document_figures(
    db: AsyncSession,
    *,
    document_id: UUID,
    figures: Sequence[FigureDraft],
    document: Document | None = None,
) -> int:
    """Persist missing ``DocumentFigure`` rows idempotently by ``figure_id``.

    Returns the number of newly inserted rows. When ``document`` is supplied and
    ``features`` is already initialized, also keeps ``figure_count`` and
    ``figure_samples`` synchronized for UI toggling.
    """
    if not figures:
        return 0
    existing_ids = set(
        await db.scalars(
            select(DocumentFigure.figure_id).where(DocumentFigure.document_id == document_id)
        )
    )
    missing = [fig for fig in figures if fig.figure_id not in existing_ids]
    if missing:
        db.add_all(
            [
                DocumentFigure(
                    document_id=document_id,
                    figure_id=fig.figure_id,
                    page_number=fig.page_number,
                    source_type=fig.source_type,
                    image_sha256=fig.image_sha256,
                    media_type=fig.media_type,
                    image_bytes=fig.image_bytes,
                    width=fig.width,
                    height=fig.height,
                    nearby_caption=fig.nearby_caption,
                )
                for fig in missing
            ]
        )
        await db.flush()

    if document is not None and isinstance(document.features, dict):
        updated = dict(document.features)
        updated["figure_count"] = len(existing_ids) + len(missing)
        samples = [fig.nearby_caption for fig in figures if fig.nearby_caption][:6]
        if samples and not updated.get("figure_samples"):
            updated["figure_samples"] = samples
        document.features = updated
    return len(missing)


async def load_accessible_figure(
    db: AsyncSession,
    *,
    document_id: UUID,
    figure_id: str,
    session_id: str,
) -> DocumentFigure | None:
    """Return a figure row only if its parent document is demo or owned by ``session_id``."""
    stmt = (
        select(DocumentFigure)
        .join(Document, Document.id == DocumentFigure.document_id)
        .where(
            Document.id == document_id,
            Document.is_demo.is_(True) | (Document.session_id == session_id),
            DocumentFigure.figure_id == figure_id,
        )
    )
    return await db.scalar(stmt)
