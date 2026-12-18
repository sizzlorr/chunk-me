"""Business logic for persisted RAG benchmark reports, failure taxonomy, and visibility."""

import json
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
from chunk_me.db.models import ArenaRun, BenchmarkReport, Document
from chunk_me.observability import ObservabilityClient, build_langfuse_trace_url
from chunk_me.schemas.arena import (
    ArenaMode,
    ArenaSide,
    RetrievalSnapshot,
    SideMetrics,
    SidePipelineConfig,
)
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.evals import ArenaEvalResult
from chunk_me.schemas.results import (
    MAX_REPORT_PAYLOAD_BYTES,
    RESERVED_SLUGS,
    SLUG_PATTERN,
    BenchmarkReportCreate,
    BenchmarkReportDetail,
    BenchmarkReportPayload,
    BenchmarkReportRunEntry,
    BenchmarkReportRunTag,
    BenchmarkReportSummary,
    BenchmarkReportUpdate,
    FailureBucketName,
    FailureTaxonomyCounts,
    FailureTaxonomySummary,
)
from chunk_me.schemas.retrieval import RetrievedChunk


class ReportNotFoundError(Exception):
    """Raised when a report does not exist or is invisible to the caller."""


class ReportPermissionError(Exception):
    """Raised when a caller lacks permission to publish, modify, or delete a report."""


class ReportSlugConflictError(Exception):
    """Raised when a requested report slug is already in use."""


class ReportPayloadTooLargeError(Exception):
    """Raised when a constructed report snapshot exceeds 10 MiB."""


class ReportRunsNotFoundError(Exception):
    """Raised when one or more requested ``arena_run_ids`` are inaccessible or missing."""


class ReportLimitExceededError(Exception):
    """Raised when a non-admin session exceeds ``max_demo_session_reports``."""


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


def _chunk_matches_ground_truth(
    chunk: RetrievedChunk,
    expected_pages: list[int],
    expected_facts: list[str],
) -> bool:
    if expected_pages and chunk.page_number is not None and chunk.page_number in expected_pages:
        return True
    if expected_facts:
        lowered = chunk.content.lower()
        return any(fact.strip().lower() in lowered for fact in expected_facts if fact.strip())
    return False


def is_abstention_entry(entry: BenchmarkReportRunEntry) -> bool:
    """Return True if a run entry is an abstention probe under any rubric/category flag."""
    rubric = entry.eval_result.rubric if entry.eval_result is not None else "standard"
    return entry.expect_abstention or entry.category == "abstention_probe" or rubric == "abstention"


def _classify_abstention_failure(
    entry: BenchmarkReportRunEntry,
    eval_side: Any,
    metrics: SideMetrics,
) -> FailureBucketName | None:
    rubric = entry.eval_result.rubric if entry.eval_result is not None else "standard"
    if eval_side is None:
        return "abstention_error" if metrics.error else None
    passed = eval_side.faithfulness >= 0.8 and (
        eval_side.answer_relevancy >= 0.8 if rubric == "abstention" else eval_side.abstained is True
    )
    return None if passed else "abstention_error"


def _classify_ground_truth_failure(
    *,
    chunks: list[RetrievedChunk],
    near_misses: list[RetrievedChunk],
    expected_pages: list[int],
    expected_facts: list[str],
    reranker_enabled: bool,
    top_k: int,
    false_abstained: bool,
) -> FailureBucketName:
    in_chunks = any(
        _chunk_matches_ground_truth(chunk, expected_pages, expected_facts) for chunk in chunks
    )
    matching_near = [
        chunk
        for chunk in near_misses
        if _chunk_matches_ground_truth(chunk, expected_pages, expected_facts)
    ]
    if not in_chunks and matching_near:
        if reranker_enabled and any(chunk.raw_rank <= top_k for chunk in matching_near):
            return "reranker_demotion"
        return "cutoff_miss"
    if not in_chunks:
        return "retrieval_or_chunking_miss"
    if false_abstained:
        return "abstention_error"
    return "synthesis_or_citation_error"


def _classify_heuristic_failure(
    *,
    eval_side: Any,
    chunks: list[RetrievedChunk],
    near_misses: list[RetrievedChunk],
    reranker_enabled: bool,
    top_k: int,
    has_invalid_cit: bool,
    false_abstained: bool,
) -> FailureBucketName:
    if false_abstained:
        if reranker_enabled and any(chunk.raw_rank <= top_k for chunk in near_misses):
            return "reranker_demotion"
        if not chunks:
            return "retrieval_or_chunking_miss"
        return "abstention_error"

    if has_invalid_cit or (eval_side.faithfulness < 0.7 and eval_side.answer_relevancy >= 0.7):
        return "synthesis_or_citation_error"

    if eval_side.answer_relevancy < 0.7:
        if reranker_enabled and any(chunk.raw_rank <= top_k for chunk in near_misses):
            return "reranker_demotion"
        if near_misses and any(chunk.final_rank <= top_k + 5 for chunk in near_misses):
            return "cutoff_miss"
        if eval_side.faithfulness >= 0.8 or not chunks:
            return "retrieval_or_chunking_miss"

    return "synthesis_or_citation_error"


def classify_side_failure(
    entry: BenchmarkReportRunEntry,
    side: ArenaSide,
) -> FailureBucketName | None:
    """Classify one side of a benchmark run into the 5 deterministic failure buckets."""
    eval_result = entry.eval_result
    eval_side = (eval_result.side_a if side == "a" else eval_result.side_b) if eval_result else None
    metrics = entry.metrics_a if side == "a" else entry.metrics_b
    retrieval = entry.retrieval_a if side == "a" else (entry.retrieval_b or entry.retrieval_a)

    if is_abstention_entry(entry):
        return _classify_abstention_failure(entry, eval_side, metrics)

    if eval_side is None:
        return None

    has_invalid_cit = len(eval_side.citation_check.invalid_indices) > 0
    false_abstained = eval_side.abstained is True
    is_failure = (
        eval_side.faithfulness < 0.7
        or eval_side.answer_relevancy < 0.7
        or has_invalid_cit
        or false_abstained
    )
    if not is_failure:
        return None

    chunks = retrieval.chunks if retrieval is not None else []
    near_misses = retrieval.near_miss_chunks if retrieval is not None else []
    reranker_enabled = (
        bool(retrieval.telemetry.reranker_enabled) if retrieval is not None else False
    )
    top_k = max(len(chunks), 1)

    if entry.expected_pages or entry.expected_facts:
        return _classify_ground_truth_failure(
            chunks=chunks,
            near_misses=near_misses,
            expected_pages=entry.expected_pages,
            expected_facts=entry.expected_facts,
            reranker_enabled=reranker_enabled,
            top_k=top_k,
            false_abstained=false_abstained,
        )

    return _classify_heuristic_failure(
        eval_side=eval_side,
        chunks=chunks,
        near_misses=near_misses,
        reranker_enabled=reranker_enabled,
        top_k=top_k,
        has_invalid_cit=has_invalid_cit,
        false_abstained=false_abstained,
    )


def _increment_bucket(
    counts: dict[FailureBucketName, int],
    bucket: FailureBucketName | None,
) -> None:
    if bucket is not None:
        counts[bucket] += 1


def _to_taxonomy_counts(counts: dict[FailureBucketName, int]) -> FailureTaxonomyCounts:
    total = sum(counts.values())
    return FailureTaxonomyCounts(
        reranker_demotion=counts["reranker_demotion"],
        cutoff_miss=counts["cutoff_miss"],
        retrieval_or_chunking_miss=counts["retrieval_or_chunking_miss"],
        synthesis_or_citation_error=counts["synthesis_or_citation_error"],
        abstention_error=counts["abstention_error"],
        total_failures=total,
    )


def compute_failure_taxonomy(payload: BenchmarkReportPayload) -> FailureTaxonomySummary:
    """Aggregate deterministic 5-bucket failure counts across Side A, Side B, and combined."""
    counts_a: dict[FailureBucketName, int] = {
        "reranker_demotion": 0,
        "cutoff_miss": 0,
        "retrieval_or_chunking_miss": 0,
        "synthesis_or_citation_error": 0,
        "abstention_error": 0,
    }
    counts_b: dict[FailureBucketName, int] = {
        "reranker_demotion": 0,
        "cutoff_miss": 0,
        "retrieval_or_chunking_miss": 0,
        "synthesis_or_citation_error": 0,
        "abstention_error": 0,
    }

    for entry in payload.runs:
        _increment_bucket(counts_a, classify_side_failure(entry, "a"))
        _increment_bucket(counts_b, classify_side_failure(entry, "b"))

    combined: dict[FailureBucketName, int] = {
        bucket: counts_a[bucket] + counts_b[bucket] for bucket in counts_a
    }
    return FailureTaxonomySummary(
        side_a=_to_taxonomy_counts(counts_a),
        side_b=_to_taxonomy_counts(counts_b),
        combined=_to_taxonomy_counts(combined),
    )


def compute_report_total_cost(payload: BenchmarkReportPayload) -> float:
    """Compute total generation + LLM reranking USD spend across all runs in ``payload``."""
    total = 0.0
    for entry in payload.runs:
        total += entry.metrics_a.cost_usd + entry.metrics_b.cost_usd
        if entry.retrieval_a is not None:
            total += entry.retrieval_a.telemetry.rerank_cost_usd
        if entry.retrieval_b is not None:
            total += entry.retrieval_b.telemetry.rerank_cost_usd
    return round(total, 6)


async def _resolve_trace_url(
    trace_id: str | None,
    *,
    settings: Settings,
    observability: ObservabilityClient | None,
) -> str | None:
    if not trace_id:
        return None
    if observability is not None and observability.enabled:
        return await observability.resolve_trace_url(trace_id)
    return build_langfuse_trace_url(
        trace_id,
        host=settings.langfuse_host,
        project_id=settings.langfuse_project_id,
    )


def _normalize_arena_mode(raw: str) -> ArenaMode:
    if raw == "model_comparison":
        return "model_comparison"
    if raw == "ablation":
        return "ablation"
    return "strategy_comparison"


async def _load_session_arena_runs(
    db: AsyncSession,
    *,
    ordered_unique_ids: list[UUID],
    session: SessionClaims,
) -> dict[UUID, tuple[ArenaRun, Document]]:
    stmt = (
        select(ArenaRun, Document)
        .join(Document, ArenaRun.document_id == Document.id)
        .where(
            ArenaRun.id.in_(ordered_unique_ids),
            ArenaRun.session_id == session.session_id,
            Document.is_demo.is_(True) | (Document.session_id == session.session_id),
        )
    )
    rows = (await db.execute(stmt)).all()
    rows_by_id: dict[UUID, tuple[ArenaRun, Document]] = {run.id: (run, doc) for run, doc in rows}

    missing = [str(run_id) for run_id in ordered_unique_ids if run_id not in rows_by_id]
    if missing:
        raise ReportRunsNotFoundError(
            f"One or more Arena runs were not found or inaccessible: {', '.join(missing[:5])}"
        )
    return rows_by_id


async def _arena_run_to_entry(
    run: ArenaRun,
    tag: BenchmarkReportRunTag | None,
    *,
    settings: Settings,
    observability: ObservabilityClient | None,
) -> BenchmarkReportRunEntry:
    retrieval_a = RetrievalSnapshot.model_validate(run.retrieval_a)
    retrieval_b = (
        RetrievalSnapshot.model_validate(run.retrieval_b) if run.retrieval_b is not None else None
    )
    metrics_a = SideMetrics.model_validate(run.metrics_a)
    metrics_b = SideMetrics.model_validate(run.metrics_b)
    eval_result = (
        ArenaEvalResult.model_validate(run.eval_result) if run.eval_result is not None else None
    )
    config_a = SidePipelineConfig.model_validate(run.config_a) if run.config_a is not None else None
    config_b = SidePipelineConfig.model_validate(run.config_b) if run.config_b is not None else None
    trace_url = await _resolve_trace_url(
        run.langfuse_trace_id,
        settings=settings,
        observability=observability,
    )
    expect_abstention = (
        (tag.expect_abstention or tag.category == "abstention_probe") if tag is not None else False
    ) or (eval_result is not None and eval_result.rubric == "abstention")

    return BenchmarkReportRunEntry(
        id=str(run.id),
        document_id=str(run.document_id),
        mode=_normalize_arena_mode(run.mode),
        query=run.query,
        suite_key=tag.suite_key if tag is not None else None,
        suite_label=tag.suite_label if tag is not None else None,
        index_a_id=str(run.index_a_id),
        index_b_id=str(run.index_b_id) if run.index_b_id is not None else None,
        model_a=run.model_a,
        model_b=run.model_b,
        retrieval_a=retrieval_a,
        retrieval_b=retrieval_b,
        response_a=run.response_a,
        response_b=run.response_b,
        metrics_a=metrics_a,
        metrics_b=metrics_b,
        eval_result=eval_result,
        config_a=config_a,
        config_b=config_b,
        langfuse_trace_id=run.langfuse_trace_id,
        langfuse_trace_url=trace_url,
        created_at=run.created_at.isoformat(),
        category=tag.category if tag is not None else None,
        expect_abstention=expect_abstention,
        expected_pages=list(tag.expected_pages) if tag is not None else [],
        expected_facts=list(tag.expected_facts) if tag is not None else [],
    )


async def build_payload_from_arena_runs(
    db: AsyncSession,
    *,
    arena_run_ids: list[UUID],
    run_tags: list[BenchmarkReportRunTag],
    side_a_label: str | None,
    side_b_label: str | None,
    session: SessionClaims,
    settings: Settings,
    observability: ObservabilityClient | None = None,
) -> tuple[BenchmarkReportPayload, str, dict[str, Any]]:
    """Build a self-contained ``BenchmarkReportPayload`` from persisted ``ArenaRun`` rows."""
    ordered_unique_ids = list(dict.fromkeys(arena_run_ids))
    rows_by_id = await _load_session_arena_runs(
        db,
        ordered_unique_ids=ordered_unique_ids,
        session=session,
    )
    tags_by_run_id = {tag.run_id: tag for tag in run_tags}

    entries: list[BenchmarkReportRunEntry] = []
    first_doc: Document | None = None
    for run_id in ordered_unique_ids:
        run, doc = rows_by_id[run_id]
        if first_doc is None:
            first_doc = doc
        entries.append(
            await _arena_run_to_entry(
                run,
                tags_by_run_id.get(run_id),
                settings=settings,
                observability=observability,
            )
        )

    payload = BenchmarkReportPayload(
        schema_version=1,
        side_a_label=side_a_label,
        side_b_label=side_b_label,
        runs=entries,
    )
    payload_json_str = json.dumps(
        payload.model_dump(mode="json"),
        separators=(",", ":"),
        ensure_ascii=False,
    )
    if len(payload_json_str.encode("utf-8")) > MAX_REPORT_PAYLOAD_BYTES:
        raise ReportPayloadTooLargeError("Constructed benchmark payload exceeds the 10 MiB limit.")

    assert first_doc is not None
    derived_meta: dict[str, Any] = {
        "document_id": str(first_doc.id),
        "document_filename": first_doc.filename,
    }
    if first_doc.features is not None:
        derived_meta["document_features"] = first_doc.features

    return payload, first_doc.filename, derived_meta


def _enrich_experiment_meta(
    base_meta: dict[str, Any],
    payload: BenchmarkReportPayload,
    taxonomy: FailureTaxonomySummary,
    total_cost_usd: float,
) -> dict[str, Any]:
    judge_models = sorted(
        {
            entry.eval_result.judge_model
            for entry in payload.runs
            if entry.eval_result is not None and entry.eval_result.judge_model
        }
    )
    models_used = sorted(
        {model for entry in payload.runs for model in (entry.model_a, entry.model_b) if model}
    )
    answerable_count = sum(1 for entry in payload.runs if not is_abstention_entry(entry))
    abstention_count = len(payload.runs) - answerable_count
    computed: dict[str, Any] = {
        "run_count": len(payload.runs),
        "answerable_count": answerable_count,
        "abstention_count": abstention_count,
        "total_cost_usd": total_cost_usd,
        "judge_models": judge_models,
        "models_used": models_used,
        "failure_taxonomy": taxonomy.model_dump(mode="json"),
    }
    return {**base_meta, **computed}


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
