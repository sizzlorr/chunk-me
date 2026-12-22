"""SQL aggregation queries for mode-aware Arena session benchmarks."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import RowMapping, text
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.schemas.arena import (
    ArenaBenchmarksResponse,
    ArenaModeCounts,
    BenchmarkBucket,
    InstructionsFilter,
)

_PROMPTED_SQL_PREDICATE = (
    "(NULLIF(BTRIM(COALESCE(ar.config_a->>'custom_instructions', '')), '') IS NOT NULL"
    " OR NULLIF(BTRIM(COALESCE(ar.config_b->>'custom_instructions', '')), '') IS NOT NULL)"
)

_FILTER_CLAUSES: dict[InstructionsFilter, str] = {
    "all": "",
    "prompted": f" AND {_PROMPTED_SQL_PREDICATE}",
    "baseline": f" AND NOT {_PROMPTED_SQL_PREDICATE}",
}


def instructions_filter_clause(instructions_filter: InstructionsFilter) -> str:
    """Return the SQL WHERE fragment for an ``InstructionsFilter`` value."""
    if instructions_filter not in _FILTER_CLAUSES:
        raise ValueError(f"Unsupported instructions_filter: {instructions_filter!r}")
    return _FILTER_CLAUSES[instructions_filter]


def _build_leaderboard_sql(
    *,
    label_a_expr: str,
    label_b_expr: str,
    include_rerank_cost: bool = False,
    instructions_filter: InstructionsFilter = "all",
) -> str:
    filter_clause = instructions_filter_clause(instructions_filter)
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


async def query_arena_benchmarks(
    db: AsyncSession,
    *,
    document_id: UUID,
    session_id: str,
    instructions_filter: InstructionsFilter = "all",
) -> ArenaBenchmarksResponse:
    """Aggregate session-wide Arena overview, model leaderboard, and strategy leaderboard."""
    params = {"document_id": document_id, "session_id": session_id}
    filter_clause = instructions_filter_clause(instructions_filter)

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
