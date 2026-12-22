"""Arena catalog, run history, and multiplexed SSE streaming endpoints."""

from collections.abc import Sequence
from datetime import datetime
from typing import cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import RowMapping, delete, select, text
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
    ArenaModeCounts,
    ArenaRetrySideRequest,
    ArenaRunRead,
    ArenaStreamRequest,
    BenchmarkBucket,
    InstructionsFilter,
    ModelCatalogItem,
)
from chunk_me.schemas.auth import SessionClaims
from chunk_me.services.arena import ArenaRunNotFoundError, ArenaService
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


_PROMPTED_SQL_PREDICATE = (
    "(NULLIF(BTRIM(COALESCE(ar.config_a->>'custom_instructions', '')), '') IS NOT NULL"
    " OR NULLIF(BTRIM(COALESCE(ar.config_b->>'custom_instructions', '')), '') IS NOT NULL)"
)


def _instructions_filter_clause(instructions_filter: InstructionsFilter) -> str:
    if instructions_filter == "prompted":
        return f" AND {_PROMPTED_SQL_PREDICATE}"
    if instructions_filter == "baseline":
        return f" AND NOT {_PROMPTED_SQL_PREDICATE}"
    return ""


def _build_leaderboard_sql(
    *,
    label_a_expr: str,
    label_b_expr: str,
    include_rerank_cost: bool = False,
    instructions_filter: InstructionsFilter = "all",
) -> str:
    filter_clause = _instructions_filter_clause(instructions_filter)
    cost_a_expr = (
        "COALESCE((ar.metrics_a->>'cost_usd')::double precision, 0.0)"
        " + COALESCE((ar.retrieval_a->'telemetry'->>'rerank_cost_usd')::double precision, 0.0)"
        if include_rerank_cost
        else "COALESCE((ar.metrics_a->>'cost_usd')::double precision, 0.0)"
    )
    cost_b_expr = (
        "COALESCE((ar.metrics_b->>'cost_usd')::double precision, 0.0)"
        " + COALESCE((ar.retrieval_b->'telemetry'->>'rerank_cost_usd')::double precision, 0.0)"
        if include_rerank_cost
        else "COALESCE((ar.metrics_b->>'cost_usd')::double precision, 0.0)"
    )
    return f"""
    WITH sides AS (
        SELECT
            {label_a_expr} AS label,
            (ar.metrics_a->>'ttft_ms')::double precision AS ttft_ms,
            COALESCE((ar.metrics_a->>'total_ms')::double precision, 0.0) AS total_ms,
            {cost_a_expr} AS cost_usd,
            CASE
                WHEN ar.eval_result IS NOT NULL AND jsonb_typeof(ar.eval_result) = 'object'
                THEN (ar.eval_result->'side_a'->>'faithfulness')::double precision
                ELSE NULL
            END AS faithfulness,
            CASE
                WHEN ar.eval_result IS NOT NULL AND jsonb_typeof(ar.eval_result) = 'object'
                THEN (ar.eval_result->'side_a'->>'answer_relevancy')::double precision
                ELSE NULL
            END AS relevancy,
            CASE WHEN ar.eval_result->>'winner' = 'a' THEN 1 ELSE 0 END AS is_win,
            CASE WHEN ar.eval_result->>'winner' = 'tie' THEN 1 ELSE 0 END AS is_tie,
            CASE WHEN ar.eval_result->>'winner' = 'b' THEN 1 ELSE 0 END AS is_loss
        FROM arena_runs ar
        JOIN documents d ON ar.document_id = d.id
        WHERE ar.document_id = :document_id
          AND ar.session_id = :session_id
          AND (d.is_demo IS TRUE OR d.session_id = :session_id)
          AND ar.mode = :mode{filter_clause}

        UNION ALL

        SELECT
            {label_b_expr} AS label,
            (ar.metrics_b->>'ttft_ms')::double precision AS ttft_ms,
            COALESCE((ar.metrics_b->>'total_ms')::double precision, 0.0) AS total_ms,
            {cost_b_expr} AS cost_usd,
            CASE
                WHEN ar.eval_result IS NOT NULL AND jsonb_typeof(ar.eval_result) = 'object'
                THEN (ar.eval_result->'side_b'->>'faithfulness')::double precision
                ELSE NULL
            END AS faithfulness,
            CASE
                WHEN ar.eval_result IS NOT NULL AND jsonb_typeof(ar.eval_result) = 'object'
                THEN (ar.eval_result->'side_b'->>'answer_relevancy')::double precision
                ELSE NULL
            END AS relevancy,
            CASE WHEN ar.eval_result->>'winner' = 'b' THEN 1 ELSE 0 END AS is_win,
            CASE WHEN ar.eval_result->>'winner' = 'tie' THEN 1 ELSE 0 END AS is_tie,
            CASE WHEN ar.eval_result->>'winner' = 'a' THEN 1 ELSE 0 END AS is_loss
        FROM arena_runs ar
        JOIN documents d ON ar.document_id = d.id
        WHERE ar.document_id = :document_id
          AND ar.session_id = :session_id
          AND (d.is_demo IS TRUE OR d.session_id = :session_id)
          AND ar.mode = :mode{filter_clause}
    )
    SELECT
        label,
        COUNT(*) AS trials,
        COALESCE(SUM(is_win), 0) AS wins,
        COALESCE(SUM(is_tie), 0) AS ties,
        COALESCE(SUM(is_loss), 0) AS losses,
        AVG(ttft_ms) AS avg_ttft_ms,
        COALESCE(AVG(total_ms), 0.0) AS avg_total_ms,
        AVG(faithfulness) AS avg_faithfulness,
        AVG(relevancy) AS avg_relevancy,
        COALESCE(SUM(cost_usd), 0.0) AS total_cost_usd
    FROM sides
    GROUP BY label
    ORDER BY wins DESC, trials DESC, label ASC
    """


def _parse_bucket_rows(rows: Sequence[RowMapping]) -> list[BenchmarkBucket]:
    buckets: list[BenchmarkBucket] = []
    for row in rows:
        avg_ttft_raw = row["avg_ttft_ms"]
        avg_faith_raw = row["avg_faithfulness"]
        avg_rel_raw = row["avg_relevancy"]
        buckets.append(
            BenchmarkBucket(
                label=str(row["label"]),
                trials=int(row["trials"]),
                wins=int(row["wins"]),
                ties=int(row["ties"]),
                losses=int(row["losses"]),
                avg_ttft_ms=(round(float(avg_ttft_raw), 2) if avg_ttft_raw is not None else None),
                avg_total_ms=round(float(row["avg_total_ms"]), 2),
                avg_faithfulness=(
                    round(float(avg_faith_raw), 3) if avg_faith_raw is not None else None
                ),
                avg_relevancy=(round(float(avg_rel_raw), 3) if avg_rel_raw is not None else None),
                total_cost_usd=round(float(row["total_cost_usd"]), 6),
            )
        )
    return buckets


async def _query_arena_benchmarks(
    db: AsyncSession,
    *,
    document_id: UUID,
    session_id: str,
    instructions_filter: InstructionsFilter = "all",
) -> ArenaBenchmarksResponse:
    """Aggregate session-wide Arena overview, model leaderboard, and strategy leaderboard."""
    params = {"document_id": document_id, "session_id": session_id}
    filter_clause = _instructions_filter_clause(instructions_filter)

    counts_stmt = text(
        f"""
        SELECT
            COUNT(*) FILTER (WHERE NOT {_PROMPTED_SQL_PREDICATE}) AS baseline_runs,
            COUNT(*) FILTER (WHERE {_PROMPTED_SQL_PREDICATE}) AS prompted_runs
        FROM arena_runs ar
        JOIN documents d ON ar.document_id = d.id
        WHERE ar.document_id = :document_id
          AND ar.session_id = :session_id
          AND (d.is_demo IS TRUE OR d.session_id = :session_id)
        """
    )
    counts_row = (await db.execute(counts_stmt, params)).mappings().one()

    overview_stmt = text(
        f"""
        SELECT
            COUNT(*) AS total_runs,
            COUNT(*) FILTER (
                WHERE ar.eval_result IS NOT NULL AND jsonb_typeof(ar.eval_result) = 'object'
            ) AS judged_runs,
            COALESCE(
                SUM(
                    COALESCE((ar.metrics_a->>'cost_usd')::double precision, 0.0)
                    + COALESCE((ar.metrics_b->>'cost_usd')::double precision, 0.0)
                    + COALESCE(
                        (ar.retrieval_a->'telemetry'->>'rerank_cost_usd')::double precision,
                        0.0
                    )
                    + COALESCE(
                        (ar.retrieval_b->'telemetry'->>'rerank_cost_usd')::double precision,
                        0.0
                    )
                ),
                0.0
            ) AS total_cost_usd,
            COUNT(*) FILTER (WHERE ar.mode = 'model_comparison') AS model_comparison_count,
            COUNT(*) FILTER (WHERE ar.mode = 'strategy_comparison') AS strategy_comparison_count,
            COUNT(*) FILTER (WHERE ar.mode = 'ablation') AS ablation_count
        FROM arena_runs ar
        JOIN documents d ON ar.document_id = d.id
        WHERE ar.document_id = :document_id
          AND ar.session_id = :session_id
          AND (d.is_demo IS TRUE OR d.session_id = :session_id){filter_clause}
        """
    )
    overview_row = (await db.execute(overview_stmt, params)).mappings().one()

    models_stmt = text(
        _build_leaderboard_sql(
            label_a_expr="ar.model_a",
            label_b_expr="ar.model_b",
            include_rerank_cost=False,
            instructions_filter=instructions_filter,
        )
    )
    strategies_stmt = text(
        _build_leaderboard_sql(
            label_a_expr=(
                "COALESCE(NULLIF(ar.retrieval_a->'telemetry'->>'strategy', ''), 'unknown')"
            ),
            label_b_expr=(
                "COALESCE(NULLIF(ar.retrieval_b->'telemetry'->>'strategy', ''), 'unknown')"
            ),
            include_rerank_cost=True,
            instructions_filter=instructions_filter,
        )
    )
    model_rows = (
        (await db.execute(models_stmt, {**params, "mode": "model_comparison"})).mappings().all()
    )
    strategy_rows = (
        (await db.execute(strategies_stmt, {**params, "mode": "strategy_comparison"}))
        .mappings()
        .all()
    )

    return ArenaBenchmarksResponse(
        document_id=document_id,
        total_runs=int(overview_row["total_runs"]),
        judged_runs=int(overview_row["judged_runs"]),
        baseline_runs=int(counts_row["baseline_runs"]),
        prompted_runs=int(counts_row["prompted_runs"]),
        total_cost_usd=round(float(overview_row["total_cost_usd"]), 6),
        mode_counts=ArenaModeCounts(
            model_comparison=int(overview_row["model_comparison_count"]),
            strategy_comparison=int(overview_row["strategy_comparison_count"]),
            ablation=int(overview_row["ablation_count"]),
        ),
        models=_parse_bucket_rows(model_rows),
        strategies=_parse_bucket_rows(strategy_rows),
    )


@router.get("/arena/benchmarks", response_model=ArenaBenchmarksResponse)
async def get_arena_benchmarks(
    document_id: UUID,
    instructions_filter: InstructionsFilter = Query(default="all"),
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> ArenaBenchmarksResponse:
    """Return server-side SQL aggregated Arena benchmarks for all persisted session runs."""
    return await _query_arena_benchmarks(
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
