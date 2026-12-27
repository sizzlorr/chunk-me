"""Builders assembling self-contained benchmark report payloads from Arena runs."""

import json
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from chunk_me.core.config import Settings
from chunk_me.db.models import ArenaRun, Document
from chunk_me.observability import ObservabilityClient, build_langfuse_trace_url
from chunk_me.schemas.arena import (
    ArenaMode,
    RetrievalSnapshot,
    SideMetrics,
    SidePipelineConfig,
)
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.evals import ArenaEvalResult
from chunk_me.schemas.results import (
    MAX_REPORT_PAYLOAD_BYTES,
    BenchmarkReportPayload,
    BenchmarkReportRunEntry,
    BenchmarkReportRunTag,
    FailureTaxonomySummary,
)
from chunk_me.services.results.errors import (
    ReportPayloadTooLargeError,
    ReportRunsNotFoundError,
)
from chunk_me.services.results.taxonomy import is_abstention_entry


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
        .options(
            defer(Document.raw_text),
            defer(Document.cleaned_raw_text),
            defer(Document.page_map),
            defer(Document.cleaned_page_map),
        )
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
