"""Deterministic offline analysis, Recall@K, latency rollups, and 5-bucket failure slicing."""

import math
from collections.abc import Mapping, Sequence

from chunk_me.bench.schemas import (
    AbstentionSummary,
    AnalysisSummary,
    AnswerableSummary,
    BatchAnalysisSummary,
    BenchmarkQuestion,
    ExperimentConfig,
    FailureChunkRef,
    FailureClassification,
    QuestionSet,
    ResolvedBatchSpec,
    SideLatencySummary,
    StageLatencyStats,
)
from chunk_me.schemas.arena import ArenaRunRead, ArenaSide
from chunk_me.schemas.results import (
    BenchmarkReportPayload,
    BenchmarkReportRunEntry,
    FailureBucketName,
)
from chunk_me.schemas.retrieval import RetrievedChunk
from chunk_me.services.results import (
    classify_side_failure,
    compute_failure_taxonomy,
    compute_report_total_cost,
)

MAX_FAILURE_SLICES = 25


def compute_percentile(values: Sequence[float], pct: float) -> float | None:
    """Compute linear-interpolated percentile (0-100) rounded to 2 decimals, or None if empty."""
    if not values:
        return None
    if pct <= 0:
        return round(min(values), 2)
    if pct >= 100:
        return round(max(values), 2)
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 2)
    rank = (pct / 100.0) * (len(ordered) - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return round(ordered[lower], 2)
    fraction = rank - lower
    interpolated = ordered[lower] + (ordered[upper] - ordered[lower]) * fraction
    return round(interpolated, 2)


def compute_retrieval_ground_truth(
    chunks: Sequence[RetrievedChunk],
    expected_pages: Sequence[int],
    expected_facts: Sequence[str],
) -> tuple[bool | None, float | None]:
    """Compute deterministic ``(Hit@K, Recall@K)`` from expected pages and facts."""
    unique_pages = list(dict.fromkeys(p for p in expected_pages if p >= 1))
    unique_facts = list(dict.fromkeys(f.strip().lower() for f in expected_facts if f.strip()))
    total_expected = len(unique_pages) + len(unique_facts)
    if total_expected == 0:
        return None, None

    retrieved_pages = {chunk.page_number for chunk in chunks if chunk.page_number is not None}
    lowered_contents = [chunk.content.lower() for chunk in chunks]

    matched_pages = sum(1 for page in unique_pages if page in retrieved_pages)
    matched_facts = sum(
        1 for fact in unique_facts if any(fact in content for content in lowered_contents)
    )
    matched_total = matched_pages + matched_facts
    return matched_total > 0, round(matched_total / total_expected, 4)


def classify_benchmark_side(
    entry: BenchmarkReportRunEntry,
    side: ArenaSide,
) -> FailureBucketName | None:
    """Delegate side failure classification to M18's shared 5-bucket classifier."""
    return classify_side_failure(entry, side)


def compute_run_cost_usd(run: ArenaRunRead) -> float:
    """Compute total generation + rerank USD spend for a single ``ArenaRunRead``."""
    rerank_a = run.retrieval_a.telemetry.rerank_cost_usd
    rerank_b = run.retrieval_b.telemetry.rerank_cost_usd if run.retrieval_b is not None else 0.0
    return round(run.metrics_a.cost_usd + run.metrics_b.cost_usd + rerank_a + rerank_b, 8)


def build_report_entry(
    run: ArenaRunRead,
    *,
    resolved_batch: ResolvedBatchSpec,
    question: BenchmarkQuestion | None,
) -> BenchmarkReportRunEntry:
    """Convert a persisted ``ArenaRunRead`` and question metadata into a report snapshot entry."""
    expect_abstention = question.expect_abstention if question is not None else False
    if run.eval_result is not None and run.eval_result.rubric == "abstention":
        expect_abstention = True

    return BenchmarkReportRunEntry(
        id=str(run.id),
        document_id=str(run.document_id),
        mode=run.mode,
        query=run.query,
        suite_key=resolved_batch.batch_id,
        suite_label=resolved_batch.batch_label,
        batch_id=run.batch_id or resolved_batch.batch_id,
        batch_index=run.batch_index,
        batch_size=run.batch_size,
        index_a_id=str(run.index_a_id),
        index_b_id=str(run.index_b_id) if run.index_b_id is not None else None,
        model_a=run.model_a,
        model_b=run.model_b,
        retrieval_a=run.retrieval_a,
        retrieval_b=run.retrieval_b,
        response_a=run.response_a,
        response_b=run.response_b,
        metrics_a=run.metrics_a,
        metrics_b=run.metrics_b,
        eval_result=run.eval_result,
        config_a=run.config_a,
        config_b=run.config_b,
        langfuse_trace_id=run.langfuse_trace_id,
        langfuse_trace_url=run.langfuse_trace_url,
        created_at=run.created_at.isoformat(),
        category=question.category if question is not None else None,
        expect_abstention=expect_abstention,
        expected_pages=list(question.expected_pages) if question is not None else [],
        expected_facts=list(question.expected_facts) if question is not None else [],
    )


def build_report_payload(
    config: ExperimentConfig,
    question_set: QuestionSet,
    runs_by_batch: Mapping[str, Sequence[tuple[str, ArenaRunRead]]],
) -> BenchmarkReportPayload:
    """Assemble a canonical ``BenchmarkReportPayload`` from batch run snapshots."""
    questions_by_id = question_set.by_id()
    entries: list[BenchmarkReportRunEntry] = []
    side_a_labels: list[str] = []
    side_b_labels: list[str] = []

    for resolved in config.resolve_all_batches():
        batch_items = runs_by_batch.get(resolved.batch_id, ())
        if not batch_items:
            continue
        side_a_labels.append(resolved.side_a_label)
        side_b_labels.append(resolved.side_b_label)
        for question_id, run in batch_items:
            entries.append(
                build_report_entry(
                    run,
                    resolved_batch=resolved,
                    question=questions_by_id.get(question_id),
                )
            )

    if not entries:
        raise ValueError("Cannot build BenchmarkReportPayload with zero completed runs.")

    unique_a = list(dict.fromkeys(side_a_labels))
    unique_b = list(dict.fromkeys(side_b_labels))
    return BenchmarkReportPayload(
        schema_version=1,
        side_a_label=unique_a[0] if len(unique_a) == 1 else "Side A",
        side_b_label=unique_b[0] if len(unique_b) == 1 else "Side B",
        runs=entries,
    )


def _mean_rounded(values: Sequence[float], digits: int = 4) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), digits)


def _is_abstention_entry(entry: BenchmarkReportRunEntry) -> bool:
    rubric = entry.eval_result.rubric if entry.eval_result is not None else "standard"
    return entry.expect_abstention or entry.category == "abstention_probe" or rubric == "abstention"


def _stage_stats(values: Sequence[float]) -> StageLatencyStats:
    return StageLatencyStats(
        count=len(values),
        p50_ms=compute_percentile(values, 50.0),
        p95_ms=compute_percentile(values, 95.0),
    )


def _compute_side_latency(
    entries: Sequence[BenchmarkReportRunEntry],
    side: ArenaSide,
) -> SideLatencySummary:
    embed_vals: list[float] = []
    db_vals: list[float] = []
    rerank_vals: list[float] = []
    ttft_vals: list[float] = []
    total_vals: list[float] = []

    for entry in entries:
        retrieval = entry.retrieval_a if side == "a" else (entry.retrieval_b or entry.retrieval_a)
        if retrieval is not None:
            embed_vals.append(retrieval.telemetry.embed_ms)
            db_vals.append(retrieval.telemetry.db_search_ms)
            rerank_vals.append(retrieval.telemetry.rerank_ms)
        metrics = entry.metrics_a if side == "a" else entry.metrics_b
        if metrics.ttft_ms is not None:
            ttft_vals.append(metrics.ttft_ms)
        total_vals.append(metrics.total_ms)

    return SideLatencySummary(
        embed_ms=_stage_stats(embed_vals),
        db_search_ms=_stage_stats(db_vals),
        rerank_ms=_stage_stats(rerank_vals),
        ttft_ms=_stage_stats(ttft_vals),
        total_ms=_stage_stats(total_vals),
    )


def _compute_answerable_summary(entries: Sequence[BenchmarkReportRunEntry]) -> AnswerableSummary:
    judged = [entry for entry in entries if entry.eval_result is not None]
    wins_a = sum(1 for entry in judged if entry.eval_result and entry.eval_result.winner == "a")
    wins_b = sum(1 for entry in judged if entry.eval_result and entry.eval_result.winner == "b")
    ties = sum(1 for entry in judged if entry.eval_result and entry.eval_result.winner == "tie")

    faith_a = [entry.eval_result.side_a.faithfulness for entry in judged if entry.eval_result]
    faith_b = [entry.eval_result.side_b.faithfulness for entry in judged if entry.eval_result]
    rel_a = [entry.eval_result.side_a.answer_relevancy for entry in judged if entry.eval_result]
    rel_b = [entry.eval_result.side_b.answer_relevancy for entry in judged if entry.eval_result]
    cit_a = [entry.eval_result.side_a.citation_accuracy for entry in judged if entry.eval_result]
    cit_b = [entry.eval_result.side_b.citation_accuracy for entry in judged if entry.eval_result]

    invalid_cit_a = sum(
        len(entry.eval_result.side_a.citation_check.invalid_indices)
        for entry in judged
        if entry.eval_result
    )
    invalid_cit_b = sum(
        len(entry.eval_result.side_b.citation_check.invalid_indices)
        for entry in judged
        if entry.eval_result
    )
    false_abs_a = sum(
        1 for entry in judged if entry.eval_result and entry.eval_result.side_a.abstained is True
    )
    false_abs_b = sum(
        1 for entry in judged if entry.eval_result and entry.eval_result.side_b.abstained is True
    )

    hits_a: list[float] = []
    hits_b: list[float] = []
    recalls_a: list[float] = []
    recalls_b: list[float] = []
    gt_count = 0

    for entry in entries:
        if not entry.expected_pages and not entry.expected_facts:
            continue
        gt_count += 1
        if entry.retrieval_a is not None:
            hit_a, rec_a = compute_retrieval_ground_truth(
                entry.retrieval_a.chunks,
                entry.expected_pages,
                entry.expected_facts,
            )
            if hit_a is not None and rec_a is not None:
                hits_a.append(1.0 if hit_a else 0.0)
                recalls_a.append(rec_a)
        retrieval_b = entry.retrieval_b or entry.retrieval_a
        if retrieval_b is not None:
            hit_b, rec_b = compute_retrieval_ground_truth(
                retrieval_b.chunks,
                entry.expected_pages,
                entry.expected_facts,
            )
            if hit_b is not None and rec_b is not None:
                hits_b.append(1.0 if hit_b else 0.0)
                recalls_b.append(rec_b)

    return AnswerableSummary(
        query_count=len(entries),
        judged_count=len(judged),
        wins_a=wins_a,
        wins_b=wins_b,
        ties=ties,
        avg_faithfulness_a=_mean_rounded(faith_a),
        avg_faithfulness_b=_mean_rounded(faith_b),
        avg_relevancy_a=_mean_rounded(rel_a),
        avg_relevancy_b=_mean_rounded(rel_b),
        avg_citation_accuracy_a=_mean_rounded(cit_a),
        avg_citation_accuracy_b=_mean_rounded(cit_b),
        invalid_citations_a=invalid_cit_a,
        invalid_citations_b=invalid_cit_b,
        false_abstentions_a=false_abs_a,
        false_abstentions_b=false_abs_b,
        ground_truth_query_count=gt_count,
        hit_at_k_a=_mean_rounded(hits_a),
        hit_at_k_b=_mean_rounded(hits_b),
        recall_at_k_a=_mean_rounded(recalls_a),
        recall_at_k_b=_mean_rounded(recalls_b),
    )


def _abstention_side_passed(entry: BenchmarkReportRunEntry, side: ArenaSide) -> bool:
    if entry.eval_result is None:
        return False
    eval_side = entry.eval_result.side_a if side == "a" else entry.eval_result.side_b
    rubric = entry.eval_result.rubric
    return eval_side.faithfulness >= 0.8 and (
        eval_side.answer_relevancy >= 0.8 if rubric == "abstention" else eval_side.abstained is True
    )


def _compute_abstention_summary(entries: Sequence[BenchmarkReportRunEntry]) -> AbstentionSummary:
    judged = [entry for entry in entries if entry.eval_result is not None]
    passed_a = sum(1 for entry in judged if _abstention_side_passed(entry, "a"))
    passed_b = sum(1 for entry in judged if _abstention_side_passed(entry, "b"))
    faith_a = [entry.eval_result.side_a.faithfulness for entry in judged if entry.eval_result]
    faith_b = [entry.eval_result.side_b.faithfulness for entry in judged if entry.eval_result]

    return AbstentionSummary(
        query_count=len(entries),
        judged_count=len(judged),
        passed_a=passed_a,
        passed_b=passed_b,
        pass_rate_a=round(passed_a / len(judged), 4) if judged else None,
        pass_rate_b=round(passed_b / len(judged), 4) if judged else None,
        avg_faithfulness_a=_mean_rounded(faith_a),
        avg_faithfulness_b=_mean_rounded(faith_b),
    )


def _to_chunk_refs(chunks: Sequence[RetrievedChunk]) -> list[FailureChunkRef]:
    return [
        FailureChunkRef(
            chunk_index=chunk.chunk_index,
            page_number=chunk.page_number,
            section_path=chunk.section_path,
            raw_rank=chunk.raw_rank,
            final_rank=chunk.final_rank,
            rrf_score=chunk.rrf_score,
            rerank_score=chunk.rerank_score,
        )
        for chunk in chunks
    ]


def _extract_failure_slices(
    *,
    resolved: ResolvedBatchSpec,
    batch_items: Sequence[tuple[str, BenchmarkReportRunEntry]],
) -> list[FailureClassification]:
    slices: list[FailureClassification] = []
    for question_id, entry in batch_items:
        for side in ("a", "b"):
            side_typed: ArenaSide = "a" if side == "a" else "b"
            bucket = classify_benchmark_side(entry, side_typed)
            eval_result = entry.eval_result
            eval_side = (
                (eval_result.side_a if side_typed == "a" else eval_result.side_b)
                if eval_result is not None
                else None
            )
            lost = (
                eval_result is not None
                and eval_result.winner != "tie"
                and eval_result.winner != side_typed
            )
            if bucket is None and not lost:
                continue

            retrieval = (
                entry.retrieval_a if side_typed == "a" else (entry.retrieval_b or entry.retrieval_a)
            )
            slices.append(
                FailureClassification(
                    batch_id=resolved.batch_id,
                    question_id=question_id,
                    run_id=entry.id,
                    side=side_typed,
                    side_label=(
                        resolved.side_a_label if side_typed == "a" else resolved.side_b_label
                    ),
                    category=entry.category,
                    expect_abstention=entry.expect_abstention,
                    bucket=bucket,
                    lost_comparison=lost,
                    query=entry.query,
                    faithfulness=eval_side.faithfulness if eval_side is not None else None,
                    answer_relevancy=(
                        eval_side.answer_relevancy if eval_side is not None else None
                    ),
                    abstained=eval_side.abstained if eval_side is not None else None,
                    invalid_citations=(
                        list(eval_side.citation_check.invalid_indices)
                        if eval_side is not None
                        else []
                    ),
                    judge_notes=eval_side.notes if eval_side is not None else "",
                    delivered_chunks=(
                        _to_chunk_refs(retrieval.chunks) if retrieval is not None else []
                    ),
                    near_miss_chunks=(
                        _to_chunk_refs(retrieval.near_miss_chunks) if retrieval is not None else []
                    ),
                )
            )
    return slices


def _slice_sort_key(item: FailureClassification) -> tuple[int, float, str, str, str]:
    bucket_priority = 0 if item.bucket is not None else 1
    faith = item.faithfulness if item.faithfulness is not None else 1.0
    rel = item.answer_relevancy if item.answer_relevancy is not None else 1.0
    avg_score = round((faith + rel) / 2.0, 4)
    return (bucket_priority, avg_score, item.batch_id, item.question_id, item.side)


def analyze_experiment(
    config: ExperimentConfig,
    question_set: QuestionSet,
    runs_by_batch: Mapping[str, Sequence[tuple[str, ArenaRunRead]]],
) -> AnalysisSummary:
    """Compute a compact, deterministic ``AnalysisSummary`` across all completed batches."""
    questions_by_id = question_set.by_id()
    all_entries: list[BenchmarkReportRunEntry] = []
    batch_summaries: list[BatchAnalysisSummary] = []
    all_slices: list[FailureClassification] = []

    for resolved in config.resolve_all_batches():
        raw_items = runs_by_batch.get(resolved.batch_id, ())
        if not raw_items:
            continue
        batch_pairs: list[tuple[str, BenchmarkReportRunEntry]] = [
            (
                question_id,
                build_report_entry(
                    run,
                    resolved_batch=resolved,
                    question=questions_by_id.get(question_id),
                ),
            )
            for question_id, run in raw_items
        ]
        entries = [entry for _, entry in batch_pairs]
        all_entries.extend(entries)

        answerable_entries = [entry for entry in entries if not _is_abstention_entry(entry)]
        abstention_entries = [entry for entry in entries if _is_abstention_entry(entry)]
        batch_payload = BenchmarkReportPayload(
            schema_version=1,
            side_a_label=resolved.side_a_label,
            side_b_label=resolved.side_b_label,
            runs=entries,
        )

        batch_summaries.append(
            BatchAnalysisSummary(
                batch_id=resolved.batch_id,
                batch_label=resolved.batch_label,
                mode=resolved.mode,
                side_a_label=resolved.side_a_label,
                side_b_label=resolved.side_b_label,
                baseline_side=resolved.baseline_side,
                total_runs=len(entries),
                total_cost_usd=compute_report_total_cost(batch_payload),
                answerable=_compute_answerable_summary(answerable_entries),
                abstention=_compute_abstention_summary(abstention_entries),
                latency_a=_compute_side_latency(entries, "a"),
                latency_b=_compute_side_latency(entries, "b"),
                failure_taxonomy=compute_failure_taxonomy(batch_payload),
            )
        )
        all_slices.extend(_extract_failure_slices(resolved=resolved, batch_items=batch_pairs))

    if not all_entries:
        raise ValueError("Cannot analyze an experiment with zero completed runs.")

    overall_payload = BenchmarkReportPayload(schema_version=1, runs=all_entries)
    sorted_slices = sorted(all_slices, key=_slice_sort_key)[:MAX_FAILURE_SLICES]

    return AnalysisSummary(
        schema_version=1,
        slug=config.shared.slug,
        title=config.shared.title,
        total_runs=len(all_entries),
        total_cost_usd=compute_report_total_cost(overall_payload),
        failure_taxonomy=compute_failure_taxonomy(overall_payload),
        batches=batch_summaries,
        top_failure_slices=sorted_slices,
    )
