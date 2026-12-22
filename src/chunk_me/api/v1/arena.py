"""Arena catalog, run history, and multiplexed SSE streaming endpoints."""

from datetime import datetime
from typing import cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.budget import require_daily_budget
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.rate_limit import require_ip_rate_limit, require_session_rate_limit
from chunk_me.core.security import get_app_settings, get_current_session
from chunk_me.db.models import ArenaRun, Document
from chunk_me.observability import ObservabilityClient, build_langfuse_trace_url
from chunk_me.schemas.arena import (
    ArenaBenchmarksResponse,
    ArenaRetrySideRequest,
    ArenaRunRead,
    ArenaStreamRequest,
    InstructionsFilter,
    ModelCatalogItem,
)
from chunk_me.schemas.auth import SessionClaims
from chunk_me.services.arena import ArenaRunNotFoundError, ArenaService
from chunk_me.services.arena.benchmarks import query_arena_benchmarks
from chunk_me.services.llm.catalog import MODEL_CATALOG, is_model_available
from chunk_me.services.retrieval import IndexNotFoundError, IndexNotReadyError

router = APIRouter(tags=["arena"])


def get_arena_service(request: Request) -> ArenaService:
    """Retrieve the ``ArenaService`` singleton from FastAPI application state."""
    return cast(ArenaService, request.app.state.arena_service)


@router.get("/models", response_model=list[ModelCatalogItem])
async def list_models(
    _session: SessionClaims = Depends(get_current_session),
    settings: Settings = Depends(get_app_settings),
) -> list[ModelCatalogItem]:
    """Return the curated allowlist of Arena models and API key availability."""
    return [
        ModelCatalogItem(
            id=spec.id,
            label=spec.label,
            provider=spec.provider,
            input_cost_per_1m=spec.input_cost_per_1m,
            output_cost_per_1m=spec.output_cost_per_1m,
            context_window=spec.context_window,
            available=is_model_available(spec, settings),
            supports_temperature=spec.supports_temperature,
        )
        for spec in MODEL_CATALOG
    ]


@router.get("/arena/benchmarks", response_model=ArenaBenchmarksResponse)
async def get_arena_benchmarks(
    document_id: UUID,
    instructions_filter: InstructionsFilter = Query(default="all"),
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> ArenaBenchmarksResponse:
    """Return server-side SQL aggregated Arena benchmarks for all persisted session runs."""
    return await query_arena_benchmarks(
        db,
        document_id=document_id,
        session_id=session.session_id,
        instructions_filter=instructions_filter,
    )


@router.get("/arena/runs", response_model=list[ArenaRunRead])
async def list_arena_runs(
    request: Request,
    document_id: UUID,
    limit: int = Query(default=20, ge=1, le=100),
    before_created_at: datetime | None = Query(default=None),
    before_id: UUID | None = Query(default=None),
    session: SessionClaims = Depends(get_current_session),
    settings: Settings = Depends(get_app_settings),
    db: AsyncSession = Depends(get_db_session),
) -> list[ArenaRunRead]:
    """Return paginated Arena runs (newest first) for the current session and document."""
    stmt = (
        select(ArenaRun)
        .join(Document, ArenaRun.document_id == Document.id)
        .where(
            ArenaRun.document_id == document_id,
            ArenaRun.session_id == session.session_id,
            Document.is_demo.is_(True) | (Document.session_id == session.session_id),
        )
    )
    if before_created_at is not None:
        if before_id is not None:
            stmt = stmt.where(
                (ArenaRun.created_at < before_created_at)
                | ((ArenaRun.created_at == before_created_at) & (ArenaRun.id < before_id))
            )
        else:
            stmt = stmt.where(ArenaRun.created_at < before_created_at)

    stmt = stmt.order_by(ArenaRun.created_at.desc(), ArenaRun.id.desc()).limit(limit)
    runs = list(await db.scalars(stmt))
    observability = getattr(request.app.state, "observability", None)
    results: list[ArenaRunRead] = []
    for run in runs:
        item = ArenaRunRead.model_validate(run)
        if item.langfuse_trace_id:
            if isinstance(observability, ObservabilityClient) and observability.enabled:
                trace_url = await observability.resolve_trace_url(item.langfuse_trace_id)
            else:
                trace_url = build_langfuse_trace_url(
                    item.langfuse_trace_id,
                    host=settings.langfuse_host,
                    project_id=settings.langfuse_project_id,
                )
            item = item.model_copy(update={"langfuse_trace_url": trace_url})
        results.append(item)
    return results


@router.delete("/arena/runs", status_code=status.HTTP_204_NO_CONTENT)
async def clear_arena_runs(
    document_id: UUID,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    """Delete all saved Arena runs for the current session on an accessible document."""
    doc_stmt = select(Document.id).where(
        Document.id == document_id,
        Document.is_demo.is_(True) | (Document.session_id == session.session_id),
    )
    accessible_doc_id = await db.scalar(doc_stmt)
    if accessible_doc_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document {document_id} was not found.",
        )

    await db.execute(
        delete(ArenaRun).where(
            ArenaRun.document_id == document_id,
            ArenaRun.session_id == session.session_id,
        )
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/arena/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_arena_run(
    run_id: UUID,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    """Delete a single saved Arena run belonging to the current session."""
    stmt = (
        select(ArenaRun)
        .join(Document, ArenaRun.document_id == Document.id)
        .where(
            ArenaRun.id == run_id,
            ArenaRun.session_id == session.session_id,
            Document.is_demo.is_(True) | (Document.session_id == session.session_id),
        )
    )
    run = await db.scalar(stmt)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Arena run {run_id} was not found.",
        )

    await db.delete(run)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/arena/stream")
async def stream_arena_comparison(
    payload: ArenaStreamRequest,
    session: SessionClaims = Depends(get_current_session),
    _rate_limit: None = Depends(require_session_rate_limit("arena", fail_closed=True)),
    _ip_rate_limit: None = Depends(require_ip_rate_limit("arena", fail_closed=True)),
    _budget: None = Depends(require_daily_budget),
    db: AsyncSession = Depends(get_db_session),
    arena_service: ArenaService = Depends(get_arena_service),
) -> StreamingResponse:
    """Stream Side A and Side B answers concurrently over a single multiplexed SSE stream."""
    try:
        await arena_service.validate_indexes(
            db,
            request=payload,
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

    return StreamingResponse(
        arena_service.stream_run(payload, session_id=session.session_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/arena/runs/{run_id}/retry-side")
async def retry_arena_run_side(
    run_id: UUID,
    payload: ArenaRetrySideRequest,
    session: SessionClaims = Depends(get_current_session),
    _rate_limit: None = Depends(require_session_rate_limit("arena", fail_closed=True)),
    _ip_rate_limit: None = Depends(require_ip_rate_limit("arena", fail_closed=True)),
    _budget: None = Depends(require_daily_budget),
    db: AsyncSession = Depends(get_db_session),
    arena_service: ArenaService = Depends(get_arena_service),
) -> StreamingResponse:
    """Re-stream a single side of an existing ``ArenaRun`` using its saved retrieval context."""
    try:
        await arena_service.load_accessible_run(
            db,
            run_id=run_id,
            session_id=session.session_id,
        )
    except ArenaRunNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    return StreamingResponse(
        arena_service.stream_retry_side(
            run_id=run_id,
            request=payload,
            session_id=session.session_id,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
