"""Admin-only operational usage and spend telemetry endpoints."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.budget import DailyBudgetTracker
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.redis import get_redis
from chunk_me.core.security import get_app_settings, require_admin_session
from chunk_me.db.models import ArenaRun, Document
from chunk_me.schemas.admin import AdminBudgetSummary, AdminUsageResponse
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.results import ProdPublishConfigResponse
from chunk_me.services.results import get_prod_publish_config

router = APIRouter(prefix="/admin", tags=["admin"])


async def _query_admin_db_stats(
    db: AsyncSession,
    *,
    now: datetime,
) -> tuple[int, int, int, int]:
    """Return ``(active_session_documents, active_sessions, demo_documents, total_arena_runs)``."""
    active_non_demo = Document.is_demo.is_(False) & (
        Document.expires_at.is_(None) | (Document.expires_at >= now)
    )
    doc_stmt = select(
        func.count(Document.id).filter(active_non_demo).label("active_session_documents"),
        func.count(func.distinct(Document.session_id))
        .filter(active_non_demo & Document.session_id.is_not(None))
        .label("active_sessions"),
        func.count(Document.id).filter(Document.is_demo.is_(True)).label("demo_documents"),
    )
    doc_row = (await db.execute(doc_stmt)).mappings().one()
    runs_stmt = select(func.count(ArenaRun.id))
    total_arena_runs = int((await db.scalar(runs_stmt)) or 0)
    return (
        int(doc_row["active_session_documents"] or 0),
        int(doc_row["active_sessions"] or 0),
        int(doc_row["demo_documents"] or 0),
        total_arena_runs,
    )


@router.get("/usage", response_model=AdminUsageResponse)
async def get_admin_usage(
    request: Request,
    _admin: SessionClaims = Depends(require_admin_session),
    redis_client: Redis = Depends(get_redis),
    settings: Settings = Depends(get_app_settings),
    db: AsyncSession = Depends(get_db_session),
) -> AdminUsageResponse:
    """Return today's Redis AI spend and active non-demo session document telemetry."""
    now = datetime.now(tz=UTC)
    tracker = getattr(request.app.state, "budget_tracker", None)
    if not isinstance(tracker, DailyBudgetTracker):
        tracker = DailyBudgetTracker(redis_client, daily_cap_usd=settings.daily_budget_usd_cap)

    budget_status = await tracker.get_status(now=now)
    active_docs, active_sessions, demo_docs, total_runs = await _query_admin_db_stats(
        db,
        now=now,
    )

    return AdminUsageResponse(
        budget=AdminBudgetSummary(
            allowed=budget_status.allowed,
            spent_usd=round(budget_status.spent_usd, 6),
            cap_usd=round(budget_status.cap_usd, 6),
            remaining_usd=round(budget_status.remaining_usd, 6),
            date_utc=budget_status.date_utc,
        ),
        active_session_documents=active_docs,
        active_sessions=active_sessions,
        demo_documents=demo_docs,
        total_arena_runs=total_runs,
        generated_at=now,
    )


@router.get("/prod-publish-config", response_model=ProdPublishConfigResponse)
async def read_prod_publish_config(
    _admin: SessionClaims = Depends(require_admin_session),
    settings: Settings = Depends(get_app_settings),
) -> ProdPublishConfigResponse:
    """Return local-dev ``Publish to Prod`` availability without exposing any credentials."""
    return get_prod_publish_config(settings)
