"""Asynchronous, idempotent document chunking and embedding indexing pipeline."""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import defer, selectinload

from chunk_me.core.logging import get_logger
from chunk_me.core.sanitization import sanitize_fallback_reason
from chunk_me.db.models import Chunk, Document, DocumentFigure, DocumentIndex
from chunk_me.schemas.chunking import ChunkingConfig, ChunkingConfigAdapter, compute_config_hash
from chunk_me.schemas.documents import PageSpan
from chunk_me.services.chunkers import (
    ChunkDraft,
    chunk_with_kv_tables,
    count_tokens,
    create_chunker,
)
from chunk_me.services.embeddings import EmbeddingProvider, EmbeddingServiceError
from chunk_me.services.index_access import IndexNotFoundError as IndexNotFoundError
from chunk_me.services.table_compressor import (
    compress_markdown_tables,
    normalize_dot_leaders,
)
from chunk_me.services.vision_captioner import VisionCaptioner


def _apply_contextual_prefix(draft: ChunkDraft, *, filename: str) -> ChunkDraft:
    """Prepend document filename and optional section path to chunk content."""
    if draft.content.startswith("[Document:"):
        return draft
    parts = [f"Document: {filename}"]
    if draft.section_path:
        parts.append(f"Section: {draft.section_path}")
    enriched = f"[{' | '.join(parts)}]\n{draft.content}"
    return replace(draft, content=enriched, token_count=count_tokens(enriched))


@dataclass(frozen=True, slots=True)
class _FigureSnapshot:
    """Immutable snapshot of ``DocumentFigure`` fields safe to read across async tasks."""

    id: UUID
    figure_id: str
    page_number: int
    source_type: str
    image_sha256: str
    image_bytes: bytes
    media_type: str
    nearby_caption: str | None
    vision_description: str | None
    vision_model: str | None


class DocumentNotFoundError(LookupError):
    """Raised when attempting to index a non-existent ``Document``."""


class DemoDocumentReadOnlyError(PermissionError):
    """Raised when attempting to mutate or delete an index belonging to a demo document."""


async def rename_index(
    db: AsyncSession,
    *,
    index_id: UUID,
    session_id: str,
    name: str | None,
    update_name: bool,
) -> DocumentIndex:
    """Load an accessible ``DocumentIndex`` and update its custom name on non-demo docs."""
    stmt = (
        select(DocumentIndex)
        .options(selectinload(DocumentIndex.document).load_only(Document.id, Document.is_demo))
        .join(Document, DocumentIndex.document_id == Document.id)
        .where(
            DocumentIndex.id == index_id,
            Document.is_demo.is_(True) | (Document.session_id == session_id),
        )
    )
    index_row = await db.scalar(stmt)
    if index_row is None:
        raise IndexNotFoundError(f"Index {index_id} was not found.")
    if index_row.document.is_demo:
        raise DemoDocumentReadOnlyError(
            "Demo documents are read-only and their indexes cannot be modified."
        )
    if update_name:
        index_row.name = name
        await db.commit()
    return index_row


class IndexingService:
    """Orchestrates idempotent chunking, batched embedding, and PostgreSQL persistence."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        embedding_provider: EmbeddingProvider,
        *,
        embedding_providers: Mapping[str, EmbeddingProvider] | None = None,
        vision_captioner: VisionCaptioner | None = None,
        batch_size: int = 64,
    ) -> None:
        self._session_factory = session_factory
        self._embedding_provider = embedding_provider
        self._embedding_providers: dict[str, EmbeddingProvider] = {
            "gemini": embedding_provider,
            **(dict(embedding_providers) if embedding_providers is not None else {}),
        }
        self._vision_captioner = vision_captioner
        self._batch_size = max(1, batch_size)
        self._active_tasks: set[asyncio.Task[DocumentIndex | None]] = set()
        self._logger = get_logger(__name__)

    def _resolve_embedding_provider(self, provider_name: str) -> EmbeddingProvider:
        provider = self._embedding_providers.get(provider_name)
        if provider is None:
            raise EmbeddingServiceError(f"Embedding provider '{provider_name}' is not configured.")
        return provider

    async def retry_failed_index(
        self,
        session: AsyncSession,
        *,
        index_row: DocumentIndex,
    ) -> None:
        """Delete partial chunks and reset a failed ``DocumentIndex`` to ``pending``."""
        await session.execute(delete(Chunk).where(Chunk.index_id == index_row.id))
        index_row.status = "pending"
        index_row.total_chunks = 0
        index_row.embedded_chunks = 0
        index_row.error_message = None
        index_row.created_at = datetime.now(tz=UTC)
        await session.flush()

    async def get_or_create_index(
        self,
        session: AsyncSession,
        *,
        document_id: UUID,
        config: ChunkingConfig,
        name: str | None = None,
    ) -> tuple[DocumentIndex, bool]:
        """Return an existing ``DocumentIndex`` or create a new ``pending`` one.

        Returns ``(index, should_process)`` where ``should_process`` is ``False`` when
        an index for ``(document_id, config_hash)`` is already ``ready``, ``pending``,
        or ``running``. Failed indexes are reset and re-queued.
        """
        cleaned_name = name.strip()[:120] if name and name.strip() else None
        if config.strip_headers_footers:
            has_cleaned = await session.scalar(
                select(Document.cleaned_raw_text.is_not(None)).where(Document.id == document_id)
            )
            if not has_cleaned:
                config = config.model_copy(update={"strip_headers_footers": False})
        if config.include_figures:
            has_figures = await session.scalar(
                select(DocumentFigure.id).where(DocumentFigure.document_id == document_id).limit(1)
            )
            if has_figures is None:
                config = config.model_copy(update={"include_figures": False})
        config_hash = compute_config_hash(config)
        stmt = select(DocumentIndex).where(
            DocumentIndex.document_id == document_id,
            DocumentIndex.config_hash == config_hash,
        )
        existing = await session.scalar(stmt)
        if existing is not None:
            if cleaned_name is not None:
                existing.name = cleaned_name
            if existing.status == "failed":
                await self.retry_failed_index(session, index_row=existing)
                return existing, True
            if cleaned_name is not None:
                await session.flush()
            return existing, False

        created = DocumentIndex(
            document_id=document_id,
            config_hash=config_hash,
            name=cleaned_name,
            strategy=config.strategy,
            config=config.model_dump(mode="json"),
            status="pending",
            total_chunks=0,
            embedded_chunks=0,
        )
        session.add(created)
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()
            raced = await session.scalar(stmt)
            if raced is None:
                raise
            if cleaned_name is not None:
                raced.name = cleaned_name
                await session.flush()
            return raced, False
        return created, True

    async def index_document(
        self,
        *,
        document_id: UUID,
        config: ChunkingConfig,
        name: str | None = None,
    ) -> DocumentIndex:
        """Chunk, embed, and persist chunks for ``(document_id, config)`` idempotently."""
        async with self._session_factory() as session:
            document = await session.get(Document, document_id)
            if document is None:
                raise DocumentNotFoundError(f"Document {document_id} does not exist.")

            index, should_process = await self.get_or_create_index(
                session,
                document_id=document_id,
                config=config,
                name=name,
            )
            await session.commit()
            if not should_process:
                return index
            index_id = index.id

        return await self.process_index(index_id=index_id)

    async def process_index(self, *, index_id: UUID) -> DocumentIndex:
        """Execute chunking and batched embedding for an existing ``DocumentIndex`` row."""
        async with self._session_factory() as session:
            index = await session.get(DocumentIndex, index_id)
            if index is None:
                raise LookupError(f"DocumentIndex {index_id} does not exist.")
            if index.status in {"ready", "running"}:
                return index

            document = await session.get(Document, index.document_id)
            if document is None:
                raise DocumentNotFoundError(f"Document {index.document_id} does not exist.")

            config = ChunkingConfigAdapter.validate_python(index.config)
            document_id = document.id
            filename = document.filename
            use_cleaned = bool(config.strip_headers_footers and document.cleaned_raw_text)
            raw_text = (
                document.cleaned_raw_text
                if use_cleaned and document.cleaned_raw_text is not None
                else document.raw_text
            )
            raw_page_spans = (
                document.cleaned_page_map
                if use_cleaned and document.cleaned_page_map is not None
                else document.page_map
            )
            page_map = [PageSpan.model_validate(span) for span in raw_page_spans]

            index.status = "running"
            await session.commit()

            try:
                provider = self._resolve_embedding_provider(config.embedding_provider)
                chunker = create_chunker(config, embedding_provider=provider)
                working_text = raw_text
                working_page_map = page_map
                if config.normalize_dot_leaders:
                    working_text, working_page_map = normalize_dot_leaders(
                        working_text,
                        working_page_map,
                    )
                if config.table_format == "key_value":
                    compressed = compress_markdown_tables(working_text, working_page_map)
                    drafts = await chunk_with_kv_tables(
                        compressed,
                        config=config,
                        chunker=chunker,
                    )
                else:
                    drafts = await chunker.chunk(working_text, page_map=working_page_map)
                if config.contextual_prefix:
                    drafts = [_apply_contextual_prefix(d, filename=filename) for d in drafts]
                if config.include_figures:
                    figure_drafts = await self._build_figure_drafts(
                        session,
                        document_id=document_id,
                        filename=filename,
                        start_chunk_index=(max((d.chunk_index for d in drafts), default=-1) + 1),
                        contextual_prefix=config.contextual_prefix,
                    )
                    drafts.extend(figure_drafts)

                parent_drafts = [d for d in drafts if d.chunk_level == "parent"]
                embeddable_drafts = [d for d in drafts if d.chunk_level != "parent"]

                index.total_chunks = len(embeddable_drafts)
                index.embedded_chunks = 0
                await session.commit()

                parent_id_map = await self._persist_parents(
                    session,
                    index_id=index_id,
                    document_id=document_id,
                    parent_drafts=parent_drafts,
                )

                for start in range(0, len(embeddable_drafts), self._batch_size):
                    batch = embeddable_drafts[start : start + self._batch_size]
                    vectors = await provider.embed_texts(
                        [draft.content for draft in batch],
                        task_type="RETRIEVAL_DOCUMENT",
                    )
                    rows = [
                        self._draft_to_chunk_row(
                            draft,
                            index_id=index_id,
                            document_id=document_id,
                            parent_id_map=parent_id_map,
                            embedding=vector,
                        )
                        for draft, vector in zip(batch, vectors, strict=True)
                    ]
                    session.add_all(rows)
                    index.embedded_chunks += len(batch)
                    await session.commit()

                index.status = "ready"
                await session.commit()
                return index
            except Exception as exc:
                await session.rollback()
                failed_index = await session.get(DocumentIndex, index_id)
                if failed_index is not None:
                    failed_index.status = "failed"
                    failed_index.error_message = sanitize_fallback_reason(
                        str(exc) or type(exc).__name__,
                        max_len=2000,
                    )
                    await session.commit()
                self._logger.exception(
                    "document_indexing_failed",
                    document_id=str(document_id),
                    index_id=str(index_id),
                    strategy=config.strategy,
                )
                raise

    def start_background_indexing_for_index(
        self,
        *,
        index_id: UUID,
    ) -> asyncio.Task[DocumentIndex | None]:
        """Schedule background chunking & embedding for an already-created ``DocumentIndex``."""

        async def _runner() -> DocumentIndex | None:
            try:
                return await self.process_index(index_id=index_id)
            except Exception:
                return None

        task: asyncio.Task[DocumentIndex | None] = asyncio.create_task(_runner())
        self._active_tasks.add(task)
        task.add_done_callback(self._active_tasks.discard)
        return task

    def start_background_indexing(
        self,
        *,
        document_id: UUID,
        config: ChunkingConfig,
    ) -> asyncio.Task[DocumentIndex | None]:
        """Schedule indexing in the background and retain a strong task reference."""

        async def _runner() -> DocumentIndex | None:
            try:
                return await self.index_document(document_id=document_id, config=config)
            except Exception:
                return None

        task: asyncio.Task[DocumentIndex | None] = asyncio.create_task(_runner())
        self._active_tasks.add(task)
        task.add_done_callback(self._active_tasks.discard)
        return task

    @staticmethod
    def _figure_sort_key(fig: DocumentFigure) -> tuple[int, int, str]:
        suffix = fig.figure_id.rsplit("-", 1)[-1]
        return (fig.page_number, int(suffix) if suffix.isdigit() else 9999, fig.figure_id)

    async def _persist_figure_caption(
        self,
        description: str,
        model: str,
        *,
        figure_db_id: UUID,
    ) -> None:
        """Persist a resolved Vision caption in an isolated session."""
        async with self._session_factory() as caption_session:
            await caption_session.execute(
                update(DocumentFigure)
                .where(DocumentFigure.id == figure_db_id)
                .values(vision_description=description, vision_model=model)
            )
            await caption_session.commit()

    async def _build_figure_drafts(
        self,
        session: AsyncSession,
        *,
        document_id: UUID,
        filename: str,
        start_chunk_index: int,
        contextual_prefix: bool,
    ) -> list[ChunkDraft]:
        figures = list(
            await session.scalars(
                select(DocumentFigure)
                .options(defer(DocumentFigure.image_bytes))
                .where(DocumentFigure.document_id == document_id)
            )
        )
        if not figures:
            return []
        figures.sort(key=self._figure_sort_key)

        uncached_ids = [
            fig.id
            for fig in figures
            if fig.vision_description is None or not fig.vision_description.strip()
        ]
        bytes_by_id: dict[UUID, bytes] = {}
        if self._vision_captioner is not None and uncached_ids:
            byte_rows = (
                await session.execute(
                    select(DocumentFigure.id, DocumentFigure.image_bytes).where(
                        DocumentFigure.id.in_(uncached_ids)
                    )
                )
            ).all()
            bytes_by_id = {row.id: row.image_bytes for row in byte_rows}

        snapshots = [
            _FigureSnapshot(
                id=fig.id,
                figure_id=fig.figure_id,
                page_number=fig.page_number,
                source_type=fig.source_type,
                image_sha256=fig.image_sha256,
                image_bytes=bytes_by_id.get(fig.id, b""),
                media_type=fig.media_type,
                nearby_caption=fig.nearby_caption,
                vision_description=fig.vision_description,
                vision_model=fig.vision_model,
            )
            for fig in figures
        ]

        # Release the read transaction before awaiting external Vision LLM calls.
        await session.commit()

        descriptions: dict[UUID, tuple[str | None, bool]] = {
            snap.id: (
                (stripped := snap.vision_description.strip()) or None,
                bool(stripped),
            )
            if snap.vision_description is not None
            else (None, False)
            for snap in snapshots
        }
        uncached_snapshots = [snap for snap in snapshots if not descriptions[snap.id][1]]
        if self._vision_captioner is not None and uncached_snapshots:
            captioner = self._vision_captioner

            async def _caption_one(snap: _FigureSnapshot) -> tuple[UUID, str | None, bool]:
                res = await captioner.caption_figure(
                    document_id=str(document_id),
                    filename=filename,
                    figure_id=snap.figure_id,
                    page_number=snap.page_number,
                    image_sha256=snap.image_sha256,
                    image_bytes=snap.image_bytes,
                    media_type=snap.media_type,
                    nearby_caption=snap.nearby_caption,
                    existing_description=snap.vision_description,
                    existing_model=snap.vision_model,
                    persist_fn=partial(self._persist_figure_caption, figure_db_id=snap.id),
                )
                return snap.id, res.vision_description, res.vision_described

            tasks = [asyncio.create_task(_caption_one(snap)) for snap in uncached_snapshots]
            try:
                for snap_id, desc, described in await asyncio.gather(*tasks):
                    descriptions[snap_id] = (desc, described)
            finally:
                pending = [task for task in tasks if not task.done()]
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)

        drafts: list[ChunkDraft] = []
        next_idx = start_chunk_index
        for snap in snapshots:
            vision_desc, vision_described = descriptions[snap.id]

            lines = [f"[Figure {snap.figure_id} | Page {snap.page_number}]"]
            if snap.nearby_caption:
                lines.append(f"Caption: {snap.nearby_caption}")
            if vision_desc:
                lines.append(f"Visual Summary: {vision_desc}")
            elif not snap.nearby_caption:
                lines.append(
                    f"Visual Summary: Embedded {snap.source_type} diagram on page "
                    f"{snap.page_number}."
                )
            content = "\n".join(lines)
            draft = ChunkDraft(
                chunk_level="standard",
                chunk_index=next_idx,
                content=content,
                token_count=count_tokens(content),
                page_number=snap.page_number,
                section_path=f"Figure {snap.figure_id}",
                start_char=0,
                end_char=0,
                metadata={
                    "is_figure": True,
                    "figure_id": snap.figure_id,
                    "figure_db_id": str(snap.id),
                    "nearby_caption": snap.nearby_caption,
                    "vision_described": vision_described,
                },
            )
            if contextual_prefix:
                draft = _apply_contextual_prefix(draft, filename=filename)
            drafts.append(draft)
            next_idx += 1
        return drafts

    async def _persist_parents(
        self,
        session: AsyncSession,
        *,
        index_id: UUID,
        document_id: UUID,
        parent_drafts: list[ChunkDraft],
    ) -> dict[int, UUID]:
        if not parent_drafts:
            return {}
        parent_rows = [
            self._draft_to_chunk_row(
                draft,
                index_id=index_id,
                document_id=document_id,
                parent_id_map={},
                embedding=None,
            )
            for draft in parent_drafts
        ]
        session.add_all(parent_rows)
        await session.flush()
        return {
            draft.chunk_index: row.id for draft, row in zip(parent_drafts, parent_rows, strict=True)
        }

    @staticmethod
    def _draft_to_chunk_row(
        draft: ChunkDraft,
        *,
        index_id: UUID,
        document_id: UUID,
        parent_id_map: dict[int, UUID],
        embedding: list[float] | None,
    ) -> Chunk:
        parent_uuid = (
            parent_id_map[draft.parent_temp_index] if draft.parent_temp_index is not None else None
        )
        return Chunk(
            index_id=index_id,
            document_id=document_id,
            parent_chunk_id=parent_uuid,
            chunk_level=draft.chunk_level,
            chunk_index=draft.chunk_index,
            content=draft.content,
            token_count=draft.token_count,
            page_number=draft.page_number,
            section_path=draft.section_path,
            metadata_json={
                "start_char": draft.start_char,
                "end_char": draft.end_char,
                **draft.metadata,
            },
            embedding=embedding,
        )
