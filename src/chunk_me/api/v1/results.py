"""CRUD API endpoints for persisted RAG benchmark reports."""

from typing import cast

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.rate_limit import require_ip_rate_limit, require_session_rate_limit
from chunk_me.core.security import (
    get_app_settings,
    get_current_session,
    get_optional_session,
    require_admin_session,
)
from chunk_me.observability import ObservabilityClient
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.results import (
    BenchmarkReportCreate,
    BenchmarkReportDetail,
    BenchmarkReportSummary,
    BenchmarkReportUpdate,
    PublishToProdRequest,
    PublishToProdResponse,
)
from chunk_me.services.results import (
    ProdPublishError,
    ReportLimitExceededError,
    ReportNotFoundError,
    ReportPayloadTooLargeError,
    ReportPermissionError,
    ReportRunsNotFoundError,
    ReportSlugConflictError,
    create_report,
    delete_report,
    get_report_for_session,
    list_reports,
    publish_report_to_prod,
    update_report,
)

router = APIRouter(prefix="/results", tags=["results"])


@router.get(
    "",
    response_model=list[BenchmarkReportSummary],
    dependencies=[Depends(require_ip_rate_limit("results_read", limit=60, window_seconds=60))],
)
async def list_benchmark_reports(
    limit: int = Query(default=50, ge=1, le=200),
    session: SessionClaims | None = Depends(get_optional_session),
    db: AsyncSession = Depends(get_db_session),
) -> list[BenchmarkReportSummary]:
    """List public benchmark reports plus private reports belonging to the active session."""
    return await list_reports(db, session=session, limit=limit)


@router.get(
    "/{id_or_slug}",
    response_model=BenchmarkReportDetail,
    dependencies=[Depends(require_ip_rate_limit("results_read", limit=60, window_seconds=60))],
)
async def get_benchmark_report(
    id_or_slug: str,
    session: SessionClaims | None = Depends(get_optional_session),
    db: AsyncSession = Depends(get_db_session),
) -> BenchmarkReportDetail:
    """Return a single benchmark report by UUID or readable slug."""
    try:
        return await get_report_for_session(db, id_or_slug=id_or_slug, session=session)
    except ReportNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "",
    response_model=BenchmarkReportDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(
            require_session_rate_limit(
                "results_write", limit=15, window_seconds=60, fail_closed=True
            )
        ),
        Depends(
            require_ip_rate_limit("results_write", limit=20, window_seconds=60, fail_closed=True)
        ),
    ],
)
async def create_benchmark_report(
    body: BenchmarkReportCreate,
    request: Request,
    session: SessionClaims = Depends(get_current_session),
    settings: Settings = Depends(get_app_settings),
    db: AsyncSession = Depends(get_db_session),
) -> BenchmarkReportDetail:
    """Persist a self-contained benchmark report from ``arena_run_ids`` or a validated payload."""
    raw_obs = getattr(request.app.state, "observability", None)
    observability = cast(ObservabilityClient | None, raw_obs) if raw_obs is not None else None
    try:
        return await create_report(
            db,
            body=body,
            session=session,
            settings=settings,
            observability=observability,
        )
    except ReportPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ReportLimitExceededError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    except ReportRunsNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ReportSlugConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ReportPayloadTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc


@router.patch(
    "/{id_or_slug}",
    response_model=BenchmarkReportDetail,
    dependencies=[
        Depends(
            require_session_rate_limit(
                "results_write", limit=20, window_seconds=60, fail_closed=True
            )
        ),
        Depends(
            require_ip_rate_limit("results_write", limit=30, window_seconds=60, fail_closed=True)
        ),
    ],
)
async def update_benchmark_report(
    id_or_slug: str,
    body: BenchmarkReportUpdate,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> BenchmarkReportDetail:
    """Update a report's title, slug, visibility, conclusions, or metadata."""
    try:
        return await update_report(db, id_or_slug=id_or_slug, body=body, session=session)
    except ReportNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ReportPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ReportSlugConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.delete(
    "/{id_or_slug}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        Depends(
            require_session_rate_limit(
                "results_write", limit=20, window_seconds=60, fail_closed=True
            )
        ),
        Depends(
            require_ip_rate_limit("results_write", limit=30, window_seconds=60, fail_closed=True)
        ),
    ],
)
async def delete_benchmark_report(
    id_or_slug: str,
    session: SessionClaims = Depends(get_current_session),
    db: AsyncSession = Depends(get_db_session),
) -> Response:
    """Delete a benchmark report owned by the active session (or any report for admin)."""
    try:
        await delete_report(db, id_or_slug=id_or_slug, session=session)
    except ReportNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ReportPermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{id_or_slug}/publish-to-prod",
    response_model=PublishToProdResponse,
    dependencies=[
        Depends(
            require_session_rate_limit(
                "results_write", limit=15, window_seconds=60, fail_closed=True
            )
        ),
        Depends(
            require_ip_rate_limit("results_write", limit=20, window_seconds=60, fail_closed=True)
        ),
    ],
)
async def publish_benchmark_report_to_prod(
    id_or_slug: str,
    body: PublishToProdRequest,
    session: SessionClaims = Depends(require_admin_session),
    settings: Settings = Depends(get_app_settings),
    db: AsyncSession = Depends(get_db_session),
) -> PublishToProdResponse:
    """Local-dev-only endpoint pushing a persisted report to ``PUBLIC_BASE_URL``."""
    try:
        return await publish_report_to_prod(
            db,
            id_or_slug=id_or_slug,
            body=body,
            session=session,
            settings=settings,
        )
    except ReportNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ProdPublishError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
