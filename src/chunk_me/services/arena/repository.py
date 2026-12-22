"""Database persistence and tenant-scoped loading helpers for Arena runs."""

from dataclasses import dataclass
from datetime import datetime
from typing import cast
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chunk_me.db.models import ArenaRun, Document, DocumentIndex
from chunk_me.schemas.arena import (
    ArenaMode,
    ArenaRetrySideRequest,
    ArenaSide,
    ArenaStreamRequest,
    RetrievalSnapshot,
    SideMetrics,
    SidePipelineConfig,
)
from chunk_me.schemas.documents import normalize_custom_instructions
from chunk_me.schemas.evals import ArenaEvalResult


class ArenaRunNotFoundError(LookupError):
    """Raised when an Arena run does not exist or is outside the caller's session."""


@dataclass(frozen=True, slots=True)
class RetryContext:
    """Resolved ORM snapshot and effective configs for retrying one Arena side."""

    document_id: UUID
    index_a_id: UUID
    index_b_id: UUID | None
    query: str
    mode: ArenaMode
    snapshot_a: RetrievalSnapshot
    snapshot_b: RetrievalSnapshot
    snapshot: RetrievalSnapshot
    model_id: str
    model_a: str
    model_b: str
    side_cfg: SidePipelineConfig
    cfg_a: SidePipelineConfig
    cfg_b: SidePipelineConfig
    config_override: dict[str, object] | None
    should_run_eval: bool
    effective_expect_abstention: bool


async def load_accessible_run(
    session: AsyncSession,
    *,
    run_id: UUID,
    session_id: str,
) -> ArenaRun:
    """Load an ``ArenaRun`` owned by ``session_id`` on an accessible document."""
    stmt = (
        select(ArenaRun)
        .join(Document, ArenaRun.document_id == Document.id)
        .where(
            ArenaRun.id == run_id,
            ArenaRun.session_id == session_id,
            Document.is_demo.is_(True) | (Document.session_id == session_id),
        )
    )
    run = await session.scalar(stmt)
    if run is None:
        raise ArenaRunNotFoundError(f"Arena run {run_id} was not found.")
    return run


async def load_trace_context(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    document_id: UUID,
    index_a_id: UUID,
    index_b_id: UUID | None,
    session_id: str,
    logger: structlog.stdlib.BoundLogger,
) -> tuple[str | None, dict[str, object] | None, dict[str, object] | None]:
    """Load document filename and index chunking configs for Langfuse trace enrichment."""
    try:
        async with session_factory() as session:
            if not hasattr(session, "scalar") or not hasattr(session, "scalars"):
                return None, None, None

            doc_stmt = select(Document.filename).where(
                Document.id == document_id,
                Document.is_demo.is_(True) | (Document.session_id == session_id),
            )
            filename = await session.scalar(doc_stmt)

            target_ids = [index_a_id]
            if index_b_id is not None and index_b_id != index_a_id:
                target_ids.append(index_b_id)

            idx_stmt = select(DocumentIndex).where(
                DocumentIndex.document_id == document_id,
                DocumentIndex.id.in_(target_ids),
            )
            index_rows = list(await session.scalars(idx_stmt))
            by_id: dict[UUID, dict[str, object]] = {
                row.id: {
                    "index_id": str(row.id),
                    "strategy": row.strategy,
                    "config_hash": row.config_hash,
                    "total_chunks": row.total_chunks,
                    "config": dict(row.config),
                }
                for row in index_rows
            }
            meta_a = by_id.get(index_a_id)
            meta_b = by_id.get(index_b_id) if index_b_id is not None else None
            return filename, meta_a, meta_b
    except Exception as exc:
        logger.debug("arena_trace_context_load_failed", error=str(exc))
        return None, None, None


async def load_document_custom_instructions(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    document_id: UUID,
    session_id: str,
    logger: structlog.stdlib.BoundLogger,
) -> str | None:
    """Load persisted ``Document.custom_instructions`` for an accessible document."""
    try:
        async with session_factory() as session:
            if not hasattr(session, "scalar"):
                return None
            stmt = select(Document.custom_instructions).where(
                Document.id == document_id,
                Document.is_demo.is_(True) | (Document.session_id == session_id),
            )
            value = await session.scalar(stmt)
            return normalize_custom_instructions(value) if isinstance(value, str) else None
    except Exception as exc:
        logger.debug("arena_doc_instructions_load_failed", error=str(exc))
        return None


async def prepare_retry_context(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    run_id: UUID,
    request: ArenaRetrySideRequest,
    session_id: str,
) -> RetryContext:
    """Load an existing ``ArenaRun`` and resolve effective side/config overrides for retry."""
    async with session_factory() as session:
        run = await load_accessible_run(
            session,
            run_id=run_id,
            session_id=session_id,
        )
        snapshot_a = RetrievalSnapshot.model_validate(run.retrieval_a)
        snapshot_b = (
            RetrievalSnapshot.model_validate(run.retrieval_b)
            if run.retrieval_b is not None
            else snapshot_a
        )
        snapshot = snapshot_b if request.side == "b" else snapshot_a
        model_id = request.model or (run.model_a if request.side == "a" else run.model_b)
        model_a = model_id if request.side == "a" else run.model_a
        model_b = model_id if request.side == "b" else run.model_b
        stored_cfg_a = (
            SidePipelineConfig.model_validate(run.config_a)
            if run.config_a
            else SidePipelineConfig()
        )
        stored_cfg_b = (
            SidePipelineConfig.model_validate(run.config_b)
            if run.config_b
            else SidePipelineConfig()
        )
        side_cfg = stored_cfg_b if request.side == "b" else stored_cfg_a
        if request.config is not None:
            # Retry reuses stored chunks & snapshotted instructions; only generation flags apply.
            side_cfg = side_cfg.model_copy(
                update={
                    "temperature": request.config.temperature,
                    "max_tokens": request.config.max_tokens,
                    "strict_citations": request.config.strict_citations,
                    "include_metadata_headers": request.config.include_metadata_headers,
                }
            )
        if request.temperature is not None:
            side_cfg = side_cfg.model_copy(update={"temperature": request.temperature})
        config_override: dict[str, object] | None = (
            side_cfg.model_dump(mode="json")
            if (request.config is not None or request.temperature is not None)
            else None
        )

        cfg_a = side_cfg if request.side == "a" else stored_cfg_a
        cfg_b = side_cfg if request.side == "b" else stored_cfg_b
        orig_metrics_a = SideMetrics.model_validate(run.metrics_a)
        orig_metrics_b = SideMetrics.model_validate(run.metrics_b)
        should_run_eval = (
            request.run_eval
            if request.run_eval is not None
            else (
                run.eval_result is not None
                or orig_metrics_a.error is not None
                or orig_metrics_b.error is not None
            )
        )
        effective_expect_abstention = (
            request.expect_abstention
            if request.expect_abstention is not None
            else (
                isinstance(run.eval_result, dict) and run.eval_result.get("rubric") == "abstention"
            )
        )
        return RetryContext(
            document_id=run.document_id,
            index_a_id=run.index_a_id,
            index_b_id=run.index_b_id,
            query=run.query,
            mode=cast(ArenaMode, run.mode),
            snapshot_a=snapshot_a,
            snapshot_b=snapshot_b,
            snapshot=snapshot,
            model_id=model_id,
            model_a=model_a,
            model_b=model_b,
            side_cfg=side_cfg,
            cfg_a=cfg_a,
            cfg_b=cfg_b,
            config_override=config_override,
            should_run_eval=should_run_eval,
            effective_expect_abstention=effective_expect_abstention,
        )


async def update_run_side(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    run_id: UUID,
    session_id: str,
    side: ArenaSide,
    model_id: str,
    response_text: str,
    metrics: SideMetrics,
    side_config: dict[str, object] | None = None,
    return_run: bool = False,
    clear_eval_result: bool = False,
    logger: structlog.stdlib.BoundLogger,
) -> ArenaRun | None:
    """Persist updated model output, metrics, and optional config for one Arena side."""
    try:
        async with session_factory() as session:
            run = await load_accessible_run(
                session,
                run_id=run_id,
                session_id=session_id,
            )
            if side == "a":
                run.model_a = model_id
                run.response_a = response_text
                run.metrics_a = metrics.model_dump(mode="json")
                if side_config is not None:
                    run.config_a = side_config
            else:
                run.model_b = model_id
                run.response_b = response_text
                run.metrics_b = metrics.model_dump(mode="json")
                if side_config is not None:
                    run.config_b = side_config
            if clear_eval_result:
                run.eval_result = None
            await session.commit()
            return run if return_run else None
    except Exception as exc:
        logger.exception(
            "arena_run_side_update_failed",
            run_id=str(run_id),
            side=side,
            error=str(exc),
        )
        return None


async def update_run_eval(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    run_id: UUID,
    session_id: str,
    eval_result: ArenaEvalResult,
    logger: structlog.stdlib.BoundLogger,
) -> None:
    """Persist an updated evaluation payload on an existing ``ArenaRun``."""
    try:
        async with session_factory() as session:
            run = await load_accessible_run(
                session,
                run_id=run_id,
                session_id=session_id,
            )
            run.eval_result = eval_result.model_dump(mode="json")
            await session.commit()
    except Exception as exc:
        logger.exception(
            "arena_run_eval_update_failed",
            run_id=str(run_id),
            error=str(exc),
        )


async def persist_run(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    run_id: UUID,
    session_id: str,
    request: ArenaStreamRequest,
    model_a: str,
    model_b: str,
    snapshot_a: dict[str, object],
    snapshot_b: dict[str, object] | None,
    response_a: str,
    response_b: str,
    metrics_a: SideMetrics,
    metrics_b: SideMetrics,
    eval_result: ArenaEvalResult | None,
    config_a: dict[str, object] | None,
    config_b: dict[str, object] | None,
    langfuse_trace_id: str | None,
    created_at: datetime,
    logger: structlog.stdlib.BoundLogger,
) -> None:
    """Insert a newly completed ``ArenaRun`` record."""
    try:
        async with session_factory() as session:
            session.add(
                ArenaRun(
                    id=run_id,
                    session_id=session_id,
                    document_id=request.document_id,
                    mode=request.mode,
                    query=request.query,
                    index_a_id=request.index_a_id,
                    index_b_id=request.index_b_id,
                    model_a=model_a,
                    model_b=model_b,
                    retrieval_a=snapshot_a,
                    retrieval_b=snapshot_b,
                    response_a=response_a,
                    response_b=response_b,
                    metrics_a=metrics_a.model_dump(mode="json"),
                    metrics_b=metrics_b.model_dump(mode="json"),
                    eval_result=(
                        eval_result.model_dump(mode="json") if eval_result is not None else None
                    ),
                    config_a=config_a,
                    config_b=config_b,
                    batch_id=request.batch_id,
                    batch_index=request.batch_index,
                    batch_size=request.batch_size,
                    langfuse_trace_id=langfuse_trace_id,
                    created_at=created_at,
                )
            )
            await session.commit()
    except Exception as exc:
        logger.exception(
            "arena_run_persist_failed",
            run_id=str(run_id),
            error=str(exc),
        )
