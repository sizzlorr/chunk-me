"""Single-pass SQL aggregation query for mode-aware Arena session benchmarks."""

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

_SINGLE_PASS_BENCHMARKS_SQL = """
WITH base_runs AS MATERIALIZED (
    SELECT
        ar.mode,
        ar.model_a,
        ar.model_b,
        COALESCE(NULLIF(ar.retrieval_a->'telemetry'->>'strategy', ''), 'unknown') AS strategy_a,
        COALESCE(NULLIF(ar.retrieval_b->'telemetry'->>'strategy', ''), 'unknown') AS strategy_b,
        (ar.metrics_a->>'ttft_ms')::double precision AS ttft_a,
        (ar.metrics_b->>'ttft_ms')::double precision AS ttft_b,
        COALESCE((ar.metrics_a->>'total_ms')::double precision, 0.0) AS total_ms_a,
        COALESCE((ar.metrics_b->>'total_ms')::double precision, 0.0) AS total_ms_b,
        COALESCE((ar.metrics_a->>'cost_usd')::double precision, 0.0) AS cost_a,
        COALESCE((ar.metrics_b->>'cost_usd')::double precision, 0.0) AS cost_b,
        COALESCE(
            (ar.retrieval_a->'telemetry'->>'rerank_cost_usd')::double precision,
            0.0
        ) AS rerank_cost_a,
        COALESCE(
            (ar.retrieval_b->'telemetry'->>'rerank_cost_usd')::double precision,
            0.0
        ) AS rerank_cost_b,
        (ar.eval_result IS NOT NULL AND jsonb_typeof(ar.eval_result) = 'object') AS is_judged,
        CASE
            WHEN ar.eval_result IS NOT NULL AND jsonb_typeof(ar.eval_result) = 'object'
            THEN (ar.eval_result->'side_a'->>'faithfulness')::double precision
            ELSE NULL
        END AS faith_a,
        CASE
            WHEN ar.eval_result IS NOT NULL AND jsonb_typeof(ar.eval_result) = 'object'
            THEN (ar.eval_result->'side_b'->>'faithfulness')::double precision
            ELSE NULL
        END AS faith_b,
        CASE
            WHEN ar.eval_result IS NOT NULL AND jsonb_typeof(ar.eval_result) = 'object'
            THEN (ar.eval_result->'side_a'->>'answer_relevancy')::double precision
            ELSE NULL
        END AS rel_a,
        CASE
            WHEN ar.eval_result IS NOT NULL AND jsonb_typeof(ar.eval_result) = 'object'
            THEN (ar.eval_result->'side_b'->>'answer_relevancy')::double precision
            ELSE NULL
        END AS rel_b,
        CASE
            WHEN ar.eval_result IS NOT NULL AND jsonb_typeof(ar.eval_result) = 'object'
            THEN ar.eval_result->>'winner'
            ELSE NULL
        END AS winner,
        (
            NULLIF(BTRIM(COALESCE(ar.config_a->>'custom_instructions', '')), '') IS NOT NULL
            OR NULLIF(BTRIM(COALESCE(ar.config_b->>'custom_instructions', '')), '') IS NOT NULL
        ) AS is_prompted
    FROM arena_runs ar
    JOIN documents d ON ar.document_id = d.id
    WHERE ar.document_id = :document_id
      AND ar.session_id = :session_id
      AND (d.is_demo IS TRUE OR d.session_id = :session_id)
),
filtered_runs AS (
    SELECT *
    FROM base_runs
    WHERE (
        CAST(:instructions_filter AS text) = 'all'
        OR (CAST(:instructions_filter AS text) = 'prompted' AND is_prompted)
        OR (CAST(:instructions_filter AS text) = 'baseline' AND NOT is_prompted)
    )
),
overview AS (
    SELECT
        'overview' AS row_type,
        '' AS label,
        COALESCE((SELECT COUNT(*) FROM base_runs WHERE NOT is_prompted), 0) AS baseline_runs,
        COALESCE((SELECT COUNT(*) FROM base_runs WHERE is_prompted), 0) AS prompted_runs,
        COUNT(*) AS total_runs,
        COUNT(*) FILTER (WHERE is_judged) AS judged_runs,
        COALESCE(SUM(cost_a + cost_b + rerank_cost_a + rerank_cost_b), 0.0) AS total_cost_usd,
        COUNT(*) FILTER (WHERE mode = 'model_comparison') AS model_comparison_count,
        COUNT(*) FILTER (WHERE mode = 'strategy_comparison') AS strategy_comparison_count,
        COUNT(*) FILTER (WHERE mode = 'ablation') AS ablation_count,
        0::bigint AS trials,
        0::bigint AS wins,
        0::bigint AS ties,
        0::bigint AS losses,
        NULL::double precision AS avg_ttft_ms,
        0.0::double precision AS avg_total_ms,
        NULL::double precision AS avg_faithfulness,
        NULL::double precision AS avg_relevancy
    FROM filtered_runs
),
side_rows AS (
    SELECT
        CASE WHEN fr.mode = 'model_comparison' THEN 'model' ELSE 'strategy' END AS row_type,
        s.label,
        s.ttft_ms,
        s.total_ms,
        s.cost_usd,
        s.faithfulness,
        s.relevancy,
        s.is_win,
        s.is_tie,
        s.is_loss
    FROM filtered_runs fr
    CROSS JOIN LATERAL (
        VALUES
            (
                CASE WHEN fr.mode = 'model_comparison' THEN fr.model_a ELSE fr.strategy_a END,
                fr.ttft_a,
                fr.total_ms_a,
                CASE
                    WHEN fr.mode = 'model_comparison' THEN fr.cost_a
                    ELSE fr.cost_a + fr.rerank_cost_a
                END,
                fr.faith_a,
                fr.rel_a,
                CASE WHEN fr.winner = 'a' THEN 1 ELSE 0 END,
                CASE WHEN fr.winner = 'tie' THEN 1 ELSE 0 END,
                CASE WHEN fr.winner = 'b' THEN 1 ELSE 0 END
            ),
            (
                CASE WHEN fr.mode = 'model_comparison' THEN fr.model_b ELSE fr.strategy_b END,
                fr.ttft_b,
                fr.total_ms_b,
                CASE
                    WHEN fr.mode = 'model_comparison' THEN fr.cost_b
                    ELSE fr.cost_b + fr.rerank_cost_b
                END,
                fr.faith_b,
                fr.rel_b,
                CASE WHEN fr.winner = 'b' THEN 1 ELSE 0 END,
                CASE WHEN fr.winner = 'tie' THEN 1 ELSE 0 END,
                CASE WHEN fr.winner = 'a' THEN 1 ELSE 0 END
            )
    ) AS s(label, ttft_ms, total_ms, cost_usd, faithfulness, relevancy, is_win, is_tie, is_loss)
    WHERE fr.mode IN ('model_comparison', 'strategy_comparison')
),
leaderboards AS (
    SELECT
        row_type,
        label,
        0::bigint AS baseline_runs,
        0::bigint AS prompted_runs,
        0::bigint AS total_runs,
        0::bigint AS judged_runs,
        COALESCE(SUM(cost_usd), 0.0) AS total_cost_usd,
        0::bigint AS model_comparison_count,
        0::bigint AS strategy_comparison_count,
        0::bigint AS ablation_count,
        COUNT(*) AS trials,
        COALESCE(SUM(is_win), 0) AS wins,
        COALESCE(SUM(is_tie), 0) AS ties,
        COALESCE(SUM(is_loss), 0) AS losses,
        AVG(ttft_ms) AS avg_ttft_ms,
        COALESCE(AVG(total_ms), 0.0) AS avg_total_ms,
        AVG(faithfulness) AS avg_faithfulness,
        AVG(relevancy) AS avg_relevancy
    FROM side_rows
    GROUP BY row_type, label
)
SELECT *
FROM (
    SELECT * FROM overview
    UNION ALL
    SELECT * FROM leaderboards
) AS combined
ORDER BY
    CASE combined.row_type WHEN 'overview' THEN 0 WHEN 'model' THEN 1 ELSE 2 END,
    combined.wins DESC,
    combined.trials DESC,
    combined.label ASC
"""


def instructions_filter_clause(instructions_filter: InstructionsFilter) -> str:
    """Return the SQL WHERE fragment for an ``InstructionsFilter`` value."""
    if instructions_filter not in _FILTER_CLAUSES:
        raise ValueError(f"Unsupported instructions_filter: {instructions_filter!r}")
    return _FILTER_CLAUSES[instructions_filter]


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
    # Validate filter value consistently with the exported helper.
    _ = instructions_filter_clause(instructions_filter)

    rows = (
        (
            await db.execute(
                text(_SINGLE_PASS_BENCHMARKS_SQL),
                {
                    "document_id": document_id,
                    "session_id": session_id,
                    "instructions_filter": instructions_filter,
                },
            )
        )
        .mappings()
        .all()
    )

    overview_row = next((row for row in rows if row["row_type"] == "overview"), None)
    model_rows = [row for row in rows if row["row_type"] == "model"]
    strategy_rows = [row for row in rows if row["row_type"] == "strategy"]

    if overview_row is None:
        return ArenaBenchmarksResponse(
            document_id=document_id,
            total_runs=0,
            judged_runs=0,
            baseline_runs=0,
            prompted_runs=0,
            total_cost_usd=0.0,
            mode_counts=ArenaModeCounts(
                model_comparison=0,
                strategy_comparison=0,
                ablation=0,
            ),
            models=[],
            strategies=[],
        )

    return ArenaBenchmarksResponse(
        document_id=document_id,
        total_runs=int(overview_row["total_runs"]),
        judged_runs=int(overview_row["judged_runs"]),
        baseline_runs=int(overview_row["baseline_runs"]),
        prompted_runs=int(overview_row["prompted_runs"]),
        total_cost_usd=round(float(overview_row["total_cost_usd"]), 6),
        mode_counts=ArenaModeCounts(
            model_comparison=int(overview_row["model_comparison_count"]),
            strategy_comparison=int(overview_row["strategy_comparison_count"]),
            ablation=int(overview_row["ablation_count"]),
        ),
        models=_parse_bucket_rows(model_rows),
        strategies=_parse_bucket_rows(strategy_rows),
    )
