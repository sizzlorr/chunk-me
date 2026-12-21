"""Slug resolution, serialization, and CRUD repository helpers for benchmark reports."""

import re
import unicodedata
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from chunk_me.core.config import Settings
from chunk_me.db.models import BenchmarkReport
from chunk_me.observability import ObservabilityClient
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.results import (
    RESERVED_SLUGS,
    SLUG_PATTERN,
    BenchmarkReportCreate,
    BenchmarkReportDetail,
    BenchmarkReportPayload,
    BenchmarkReportSummary,
    BenchmarkReportUpdate,
    FailureTaxonomySummary,
)
from chunk_me.services.results.builder import (
    _enrich_experiment_meta,
    build_payload_from_arena_runs,
)
from chunk_me.services.results.errors import (
    ReportLimitExceededError,
    ReportNotFoundError,
    ReportPermissionError,
    ReportSlugConflictError,
)
from chunk_me.services.results.taxonomy import (
    compute_failure_taxonomy,
    compute_report_total_cost,
)


def slugify_title(title: str) -> str:
    """Convert an arbitrary report title into a valid URL-safe slug."""
    normalized = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)[:70].strip("-")
    if len(slug) < 3 or slug in RESERVED_SLUGS or not SLUG_PATTERN.match(slug):
        slug = f"report-{slug}" if slug else "report-benchmark"
        slug = slug[:70].strip("-")
    if len(slug) < 3 or slug in RESERVED_SLUGS or not SLUG_PATTERN.match(slug):
        return "report-benchmark"
    return slug


async def resolve_unique_slug(
    db: AsyncSession,
    requested_slug: str | None,
    title: str,
    *,
    exclude_report_id: UUID | None = None,
) -> str:
    """Verify explicit slug availability or auto-generate a unique slug from ``title``."""
    if requested_slug is not None:
        stmt = select(BenchmarkReport.id).where(BenchmarkReport.slug == requested_slug)
        if exclude_report_id is not None:
            stmt = stmt.where(BenchmarkReport.id != exclude_report_id)
        existing_id = await db.scalar(stmt)
        if existing_id is not None:
            raise ReportSlugConflictError(
                f"Benchmark report slug '{requested_slug}' is already in use."
            )
        return requested_slug

    base = slugify_title(title)
    slug_stmt = select(BenchmarkReport.slug).where(
        BenchmarkReport.slug.is_not(None),
        (BenchmarkReport.slug == base) | BenchmarkReport.slug.like(f"{base[:74]}-%"),
    )
    if exclude_report_id is not None:
        slug_stmt = slug_stmt.where(BenchmarkReport.id != exclude_report_id)
    existing_slugs = {row for row in (await db.scalars(slug_stmt)).all() if row is not None}

    if base not in existing_slugs:
        return base

    prefix = base[:74].rstrip("-")
    for idx in range(2, 100):
        candidate = f"{prefix}-{idx}"
        if candidate not in existing_slugs and candidate not in RESERVED_SLUGS:
            return candidate

    return f"{prefix[:68]}-{uuid4().hex[:6]}"


def _is_report_owner(report: BenchmarkReport, session: SessionClaims | None) -> bool:
    if session is None:
        return False
    return session.role == "admin" or report.session_id == session.session_id


def _can_read_report(report: BenchmarkReport, session: SessionClaims | None) -> bool:
    return report.is_public or _is_report_owner(report, session)


def _deserialize_payload(report: BenchmarkReport) -> BenchmarkReportPayload:
    return BenchmarkReportPayload.model_validate(report.payload_json)


def _parse_cached_summary_stats(
    report: BenchmarkReport,
) -> tuple[int, float, FailureTaxonomySummary] | None:
    meta = report.experiment_meta or {}
    cached_taxonomy = meta.get("failure_taxonomy")
    cached_run_count = meta.get("run_count")
    cached_cost = meta.get("total_cost_usd")
    if (
        isinstance(cached_taxonomy, dict)
        and isinstance(cached_run_count, int)
        and not isinstance(cached_run_count, bool)
        and cached_run_count >= 0
        and isinstance(cached_cost, (int, float))
        and not isinstance(cached_cost, bool)
        and cached_cost >= 0
    ):
        try:
            taxonomy = FailureTaxonomySummary.model_validate(cached_taxonomy)
            return cached_run_count, float(cached_cost), taxonomy
        except ValueError:
            pass
    return None


def _has_cached_summary_stats(report: BenchmarkReport) -> bool:
    return _parse_cached_summary_stats(report) is not None


def _extract_summary_stats(
    report: BenchmarkReport,
) -> tuple[int, float, FailureTaxonomySummary]:
    cached = _parse_cached_summary_stats(report)
    if cached is not None:
        return cached

    payload = _deserialize_payload(report)
    return (
        len(payload.runs),
        compute_report_total_cost(payload),
        compute_failure_taxonomy(payload),
    )


def serialize_report_summary(
    report: BenchmarkReport,
    session: SessionClaims | None,
) -> BenchmarkReportSummary:
    """Serialize a ``BenchmarkReport`` ORM row into ``BenchmarkReportSummary``."""
    run_count, total_cost_usd, taxonomy = _extract_summary_stats(report)
    return BenchmarkReportSummary(
        id=report.id,
        slug=report.slug,
        is_public=report.is_public,
        is_owner=_is_report_owner(report, session),
        title=report.title,
        document_filename=report.document_filename,
        experiment_meta=dict(report.experiment_meta or {}),
        run_count=run_count,
        total_cost_usd=total_cost_usd,
        failure_taxonomy=taxonomy,
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


def serialize_report_detail(
    report: BenchmarkReport,
    session: SessionClaims | None,
) -> BenchmarkReportDetail:
    """Serialize a ``BenchmarkReport`` ORM row into ``BenchmarkReportDetail``."""
    payload = _deserialize_payload(report)
    taxonomy = compute_failure_taxonomy(payload)
    total_cost_usd = compute_report_total_cost(payload)
    return BenchmarkReportDetail(
        id=report.id,
        slug=report.slug,
        is_public=report.is_public,
        is_owner=_is_report_owner(report, session),
        title=report.title,
        document_filename=report.document_filename,
        experiment_meta=dict(report.experiment_meta or {}),
        run_count=len(payload.runs),
        total_cost_usd=total_cost_usd,
        failure_taxonomy=taxonomy,
        created_at=report.created_at,
        updated_at=report.updated_at,
        payload=payload,
        conclusions_md=report.conclusions_md,
    )


async def lookup_report(db: AsyncSession, id_or_slug: str) -> BenchmarkReport | None:
    """Find a ``BenchmarkReport`` by UUID first, falling back to unique ``slug``."""
    cleaned = id_or_slug.strip()
    if not cleaned:
        return None
    try:
        report_uuid = UUID(cleaned)
    except ValueError:
        report_uuid = None

    if report_uuid is not None:
        return await db.scalar(select(BenchmarkReport).where(BenchmarkReport.id == report_uuid))
    return await db.scalar(select(BenchmarkReport).where(BenchmarkReport.slug == cleaned))


async def list_reports(
    db: AsyncSession,
    *,
    session: SessionClaims | None,
    limit: int = 50,
) -> list[BenchmarkReportSummary]:
    """List public reports plus any private reports owned by ``session``."""
    stmt = select(BenchmarkReport).options(
        defer(BenchmarkReport.payload_json),
        defer(BenchmarkReport.conclusions_md),
    )
    if session is None:
        stmt = stmt.where(BenchmarkReport.is_public.is_(True))
    elif session.role != "admin":
        stmt = stmt.where(
            BenchmarkReport.is_public.is_(True) | (BenchmarkReport.session_id == session.session_id)
        )

    stmt = stmt.order_by(BenchmarkReport.created_at.desc(), BenchmarkReport.id.desc()).limit(limit)
    reports = list(await db.scalars(stmt))
    for report in reports:
        if not _has_cached_summary_stats(report) and "payload_json" in inspect(report).unloaded:
            await db.refresh(report, attribute_names=["payload_json"])
    return [serialize_report_summary(report, session) for report in reports]


async def get_report_for_session(
    db: AsyncSession,
    *,
    id_or_slug: str,
    session: SessionClaims | None,
) -> BenchmarkReportDetail:
    """Fetch a single report by UUID or slug enforcing visibility isolation."""
    report = await lookup_report(db, id_or_slug)
    if report is None or not _can_read_report(report, session):
        raise ReportNotFoundError(f"Benchmark report '{id_or_slug}' was not found.")
    return serialize_report_detail(report, session)


async def create_report(
    db: AsyncSession,
    *,
    body: BenchmarkReportCreate,
    session: SessionClaims,
    settings: Settings,
    observability: ObservabilityClient | None = None,
) -> BenchmarkReportDetail:
    """Persist a new self-contained benchmark report for the active session."""
    if body.is_public and session.role != "admin":
        raise ReportPermissionError("Only admin sessions can publish public benchmark reports.")
    if body.slug is not None and session.role != "admin":
        raise ReportPermissionError("Only admin sessions can set custom report slugs.")

    if session.role != "admin":
        count_stmt = select(func.count(BenchmarkReport.id)).where(
            BenchmarkReport.session_id == session.session_id
        )
        existing_count = int((await db.scalar(count_stmt)) or 0)
        if existing_count >= settings.max_demo_session_reports:
            raise ReportLimitExceededError(
                f"Demo session report limit reached ({settings.max_demo_session_reports} "
                "reports). Delete an existing report before saving another."
            )

    derived_meta: dict[str, Any] = {}
    if body.arena_run_ids is not None:
        payload, inferred_filename, derived_meta = await build_payload_from_arena_runs(
            db,
            arena_run_ids=body.arena_run_ids,
            run_tags=body.run_tags,
            side_a_label=body.side_a_label,
            side_b_label=body.side_b_label,
            session=session,
            settings=settings,
            observability=observability,
        )
        document_filename = (body.document_filename or inferred_filename)[:255]
    else:
        assert body.payload is not None
        payload = body.payload
        if (body.side_a_label is not None and payload.side_a_label is None) or (
            body.side_b_label is not None and payload.side_b_label is None
        ):
            payload = payload.model_copy(
                update={
                    "side_a_label": payload.side_a_label or body.side_a_label,
                    "side_b_label": payload.side_b_label or body.side_b_label,
                }
            )
        assert body.document_filename is not None
        document_filename = body.document_filename[:255]

    taxonomy = compute_failure_taxonomy(payload)
    total_cost_usd = compute_report_total_cost(payload)
    merged_meta = _enrich_experiment_meta(
        {**derived_meta, **body.experiment_meta},
        payload,
        taxonomy,
        total_cost_usd,
    )
    resolved_slug = await resolve_unique_slug(db, body.slug, body.title)

    report = BenchmarkReport(
        slug=resolved_slug,
        session_id=session.session_id,
        is_public=body.is_public,
        title=body.title,
        document_filename=document_filename,
        experiment_meta=merged_meta,
        payload_json=payload.model_dump(mode="json"),
        conclusions_md=body.conclusions_md,
    )
    db.add(report)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ReportSlugConflictError(
            f"Benchmark report slug '{resolved_slug}' is already in use."
        ) from exc
    await db.refresh(report)
    return serialize_report_detail(report, session)


async def update_report(
    db: AsyncSession,
    *,
    id_or_slug: str,
    body: BenchmarkReportUpdate,
    session: SessionClaims,
) -> BenchmarkReportDetail:
    """Update a report's title, slug, visibility, conclusions, or metadata."""
    report = await lookup_report(db, id_or_slug)
    if report is None:
        raise ReportNotFoundError(f"Benchmark report '{id_or_slug}' was not found.")

    if not _is_report_owner(report, session):
        if not report.is_public:
            raise ReportNotFoundError(f"Benchmark report '{id_or_slug}' was not found.")
        raise ReportPermissionError("You do not have permission to edit this benchmark report.")

    if body.is_public is True and session.role != "admin":
        raise ReportPermissionError("Only admin sessions can publish public benchmark reports.")
    if body.slug is not None and session.role != "admin":
        raise ReportPermissionError("Only admin sessions can set custom report slugs.")

    if body.title is not None:
        report.title = body.title
    if body.slug is not None:
        report.slug = await resolve_unique_slug(
            db,
            body.slug,
            report.title,
            exclude_report_id=report.id,
        )
    if body.is_public is not None:
        report.is_public = body.is_public
    if body.conclusions_md is not None:
        report.conclusions_md = body.conclusions_md
    if body.experiment_meta is not None:
        payload = _deserialize_payload(report)
        taxonomy = compute_failure_taxonomy(payload)
        total_cost_usd = compute_report_total_cost(payload)
        report.experiment_meta = _enrich_experiment_meta(
            body.experiment_meta,
            payload,
            taxonomy,
            total_cost_usd,
        )

    report.updated_at = datetime.now(tz=UTC)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ReportSlugConflictError(
            f"Benchmark report slug '{report.slug}' is already in use."
        ) from exc
    await db.refresh(report)
    return serialize_report_detail(report, session)


async def delete_report(
    db: AsyncSession,
    *,
    id_or_slug: str,
    session: SessionClaims,
) -> None:
    """Delete a benchmark report owned by ``session`` (or any report for ``admin``)."""
    report = await lookup_report(db, id_or_slug)
    if report is None:
        raise ReportNotFoundError(f"Benchmark report '{id_or_slug}' was not found.")

    if not _is_report_owner(report, session):
        if not report.is_public:
            raise ReportNotFoundError(f"Benchmark report '{id_or_slug}' was not found.")
        raise ReportPermissionError("You do not have permission to delete this benchmark report.")

    await db.delete(report)
    await db.commit()
