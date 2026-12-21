"""Deterministic 5-bucket failure taxonomy and USD spend rollup for benchmark reports."""

from typing import Any

from chunk_me.schemas.arena import ArenaSide, SideMetrics
from chunk_me.schemas.results import (
    BenchmarkReportPayload,
    BenchmarkReportRunEntry,
    FailureBucketName,
    FailureTaxonomyCounts,
    FailureTaxonomySummary,
)
from chunk_me.schemas.retrieval import RetrievedChunk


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
