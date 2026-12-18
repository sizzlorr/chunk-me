"""Offline batch selection and dry-run USD cost / wall-clock latency estimation."""

from collections.abc import Sequence

from chunk_me.bench.schemas import (
    BatchDryRunEstimate,
    DryRunEstimate,
    ExperimentConfig,
    QuestionSet,
    ResolvedBatchSpec,
)
from chunk_me.core.model_catalog import calculate_cost_usd

DEFAULT_JUDGE_MODEL = "gemini-3.5-flash-lite"


def select_batches(
    config: ExperimentConfig,
    batch_ids: Sequence[str] | None = None,
) -> list[ResolvedBatchSpec]:
    """Filter ``config.resolve_all_batches()`` by ``batch_ids`` and validate unknown IDs."""
    selected_batch_ids = set(batch_ids) if batch_ids is not None else None
    resolved_batches = [
        resolved
        for resolved in config.resolve_all_batches()
        if selected_batch_ids is None or resolved.batch_id in selected_batch_ids
    ]
    if selected_batch_ids is not None:
        known_ids = {batch.id for batch in config.batches}
        unknown = sorted(selected_batch_ids - known_ids)
        if unknown:
            raise KeyError(f"Unknown batch_id(s): {', '.join(unknown)}")
    return resolved_batches


def _estimate_side_cost_range(
    model_id: str,
    *,
    reranker_enabled: bool,
    reranker_model: str | None,
    llm_reranker_model: str | None,
    include_rerank_cost: bool,
) -> tuple[float, float]:
    low = calculate_cost_usd(model_id, input_tokens=1500, output_tokens=250)
    high = calculate_cost_usd(model_id, input_tokens=4500, output_tokens=700)
    if include_rerank_cost and reranker_enabled and reranker_model == "llm_listwise":
        rerank_model = llm_reranker_model or DEFAULT_JUDGE_MODEL
        low += calculate_cost_usd(rerank_model, input_tokens=1500, output_tokens=120)
        high += calculate_cost_usd(rerank_model, input_tokens=3000, output_tokens=250)
    return low, high


def estimate_dry_run(
    config: ExperimentConfig,
    question_set: QuestionSet,
    *,
    batch_ids: Sequence[str] | None = None,
) -> DryRunEstimate:
    """Estimate index jobs, query counts, USD spend range, and wall-clock time offline."""
    resolved_batches = select_batches(config, batch_ids)

    required_indexes: list[str] = []
    seen_indexes: set[str] = set()
    batch_estimates: list[BatchDryRunEstimate] = []
    total_queries = 0
    answerable_queries = 0
    abstention_queries = 0
    total_low = 0.0
    total_high = 0.0
    sec_low = 0.0
    sec_high = 0.0

    for resolved in resolved_batches:
        for idx_key in (resolved.index_a_key, resolved.index_b_key):
            if idx_key not in seen_indexes:
                seen_indexes.add(idx_key)
                required_indexes.append(idx_key)

        questions = question_set.select_for_batch(resolved)
        q_count = len(questions)
        total_queries += q_count
        abst_count = sum(
            1 for q in questions if q.expect_abstention or q.category == "abstention_probe"
        )
        abstention_queries += abst_count
        answerable_queries += q_count - abst_count

        a_low, a_high = _estimate_side_cost_range(
            resolved.model_a,
            reranker_enabled=resolved.config_a.use_reranker,
            reranker_model=resolved.config_a.reranker_model,
            llm_reranker_model=resolved.config_a.llm_reranker_model,
            include_rerank_cost=True,
        )
        b_low, b_high = _estimate_side_cost_range(
            resolved.model_b,
            reranker_enabled=resolved.config_b.use_reranker,
            reranker_model=resolved.config_b.reranker_model,
            llm_reranker_model=resolved.config_b.llm_reranker_model,
            include_rerank_cost=resolved.mode != "model_comparison",
        )
        judge_low = 0.0
        judge_high = 0.0
        if resolved.run_eval:
            judge_id = resolved.judge_model or DEFAULT_JUDGE_MODEL
            judge_low = calculate_cost_usd(judge_id, input_tokens=4000, output_tokens=500)
            judge_high = calculate_cost_usd(judge_id, input_tokens=8000, output_tokens=900)

        per_query_low = a_low + b_low + judge_low
        per_query_high = a_high + b_high + judge_high
        b_cost_low = round(per_query_low * q_count, 6)
        b_cost_high = round(per_query_high * q_count, 6)
        b_sec_low = round((4.0 if resolved.run_eval else 2.0) * q_count, 1)
        b_sec_high = round((15.0 if resolved.run_eval else 8.0) * q_count, 1)

        total_low += b_cost_low
        total_high += b_cost_high
        sec_low += b_sec_low
        sec_high += b_sec_high

        batch_estimates.append(
            BatchDryRunEstimate(
                batch_id=resolved.batch_id,
                batch_label=resolved.batch_label,
                mode=resolved.mode,
                query_count=q_count,
                estimated_cost_usd_low=b_cost_low,
                estimated_cost_usd_high=b_cost_high,
                estimated_seconds_low=b_sec_low,
                estimated_seconds_high=b_sec_high,
            )
        )

    return DryRunEstimate(
        slug=config.shared.slug,
        title=config.shared.title,
        required_indexes=required_indexes,
        total_queries=total_queries,
        answerable_queries=answerable_queries,
        abstention_queries=abstention_queries,
        estimated_cost_usd_low=round(total_low, 6),
        estimated_cost_usd_high=round(total_high, 6),
        estimated_seconds_low=round(sec_low, 1),
        estimated_seconds_high=round(sec_high, 1),
        baseline_warnings=config.baseline_warnings(),
        batches=batch_estimates,
    )
