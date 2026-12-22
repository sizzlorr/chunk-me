"""Live PostgreSQL integration tests for mode-aware SQL Arena benchmarks."""

import os
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from chunk_me.core.database import create_session_factory, prepare_asyncpg_engine_args
from chunk_me.db.models import ArenaRun, Document, DocumentIndex
from chunk_me.services.arena.benchmarks import query_arena_benchmarks

_DEFAULT_LOCAL_DB_URL = "postgresql+asyncpg://chunkme:chunkme@localhost:5432/chunkme"


def _resolve_integration_db_url() -> str:
    env_url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if env_url:
        return env_url
    dotenv_path = Path(".env")
    if dotenv_path.is_file():
        for line in dotenv_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("DATABASE_URL="):
                raw = stripped.split("=", 1)[1].strip().strip('"').strip("'")
                if raw.startswith("postgresql+asyncpg://"):
                    return raw
    return _DEFAULT_LOCAL_DB_URL


@pytest.fixture
async def pg_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Provide an AsyncSession factory connected to a migrated Postgres database."""
    raw_url = _resolve_integration_db_url()
    clean_url, connect_args = prepare_asyncpg_engine_args(raw_url)
    engine: AsyncEngine = create_async_engine(clean_url, connect_args=connect_args)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


def _retrieval_snapshot(strategy: str, *, rerank_cost_usd: float = 0.0) -> dict[str, object]:
    return {
        "chunks": [],
        "telemetry": {
            "embed_ms": 2.0,
            "db_search_ms": 4.0,
            "rerank_ms": 5.0,
            "total_ms": 11.0,
            "dense_candidates": 4,
            "sparse_candidates": 2,
            "fused_candidates": 5,
            "hydrated_candidates": 5,
            "reranker_enabled": True,
            "rerank_cost_usd": rerank_cost_usd,
            "strategy": strategy,
        },
    }


def _side_metrics(
    side: str,
    model: str,
    *,
    ttft_ms: float | None,
    total_ms: float,
    cost_usd: float,
) -> dict[str, object]:
    return {
        "side": side,
        "model": model,
        "ttft_ms": ttft_ms,
        "total_ms": total_ms,
        "input_tokens": 100,
        "output_tokens": 25,
        "cost_usd": cost_usd,
        "error": None,
    }


def _eval_payload(
    *,
    winner: str,
    faith_a: float,
    rel_a: float,
    faith_b: float,
    rel_b: float,
) -> dict[str, object]:
    check = {
        "cited_indices": [1],
        "valid_indices": [1],
        "invalid_indices": [],
        "total_citations": 1,
        "has_citations": True,
        "syntax_accuracy": 1.0,
    }
    return {
        "side_a": {
            "faithfulness": faith_a,
            "answer_relevancy": rel_a,
            "citation_accuracy": 1.0,
            "notes": "ok",
            "citation_check": check,
        },
        "side_b": {
            "faithfulness": faith_b,
            "answer_relevancy": rel_b,
            "citation_accuracy": 1.0,
            "notes": "ok",
            "citation_check": check,
        },
        "winner": winner,
        "reasoning": "test",
        "judge_model": "gemini-3.5-flash-lite",
        "eval_ms": 120.0,
        "used_fallback": False,
    }


async def test_query_arena_benchmarks_separates_modes_and_enforces_session_scope(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify SQL benchmarks isolate modes (no double-counting) and filter by session."""
    doc_id = uuid4()
    idx_rec = uuid4()
    idx_pc = uuid4()
    target_session = f"sess-bench-{uuid4().hex}"
    other_session = f"sess-other-{uuid4().hex}"

    async with pg_session_factory() as db:
        db.add(
            Document(
                id=doc_id,
                session_id=target_session,
                is_demo=False,
                filename="bench.md",
                content_type="text/markdown",
                byte_size=128,
                sha256=uuid4().hex * 2,
                raw_text="Benchmark doc",
                page_map=[{"page": 1, "start_char": 0, "end_char": 13}],
            )
        )
        db.add_all(
            [
                DocumentIndex(
                    id=idx_rec,
                    document_id=doc_id,
                    strategy="recursive",
                    config={"strategy": "recursive"},
                    config_hash=uuid4().hex,
                    status="ready",
                    total_chunks=3,
                    embedded_chunks=3,
                ),
                DocumentIndex(
                    id=idx_pc,
                    document_id=doc_id,
                    strategy="parent_child",
                    config={"strategy": "parent_child"},
                    config_hash=uuid4().hex,
                    status="ready",
                    total_chunks=5,
                    embedded_chunks=5,
                ),
            ]
        )
        await db.flush()

        db.add_all(
            [
                # 1. model_comparison (judged, A wins)
                ArenaRun(
                    id=uuid4(),
                    session_id=target_session,
                    document_id=doc_id,
                    mode="model_comparison",
                    query="Q1",
                    index_a_id=idx_rec,
                    index_b_id=None,
                    model_a="model-alpha",
                    model_b="model-beta",
                    retrieval_a=_retrieval_snapshot("recursive", rerank_cost_usd=0.0005),
                    retrieval_b=None,
                    response_a="A1",
                    response_b="B1",
                    metrics_a=_side_metrics(
                        "a", "model-alpha", ttft_ms=100.0, total_ms=300.0, cost_usd=0.001
                    ),
                    metrics_b=_side_metrics(
                        "b", "model-beta", ttft_ms=200.0, total_ms=500.0, cost_usd=0.002
                    ),
                    eval_result=_eval_payload(
                        winner="a", faith_a=1.0, rel_a=0.9, faith_b=0.8, rel_b=0.7
                    ),
                ),
                # 2. model_comparison (tie, model-beta has ttft_ms=None)
                ArenaRun(
                    id=uuid4(),
                    session_id=target_session,
                    document_id=doc_id,
                    mode="model_comparison",
                    query="Q2",
                    index_a_id=idx_rec,
                    index_b_id=None,
                    model_a="model-alpha",
                    model_b="model-beta",
                    retrieval_a=_retrieval_snapshot("recursive"),
                    retrieval_b=None,
                    response_a="A2",
                    response_b="B2",
                    metrics_a=_side_metrics(
                        "a", "model-alpha", ttft_ms=150.0, total_ms=400.0, cost_usd=0.001
                    ),
                    metrics_b=_side_metrics(
                        "b", "model-beta", ttft_ms=None, total_ms=600.0, cost_usd=0.002
                    ),
                    eval_result=_eval_payload(
                        winner="tie", faith_a=0.9, rel_a=0.9, faith_b=0.9, rel_b=0.9
                    ),
                ),
                # 3. strategy_comparison (shared model-alpha must NOT appear in model leaderboard)
                ArenaRun(
                    id=uuid4(),
                    session_id=target_session,
                    document_id=doc_id,
                    mode="strategy_comparison",
                    query="Q3",
                    index_a_id=idx_rec,
                    index_b_id=idx_pc,
                    model_a="model-alpha",
                    model_b="model-alpha",
                    retrieval_a=_retrieval_snapshot("recursive", rerank_cost_usd=0.0003),
                    retrieval_b=_retrieval_snapshot("parent_child", rerank_cost_usd=0.0007),
                    response_a="A3",
                    response_b="B3",
                    metrics_a=_side_metrics(
                        "a", "model-alpha", ttft_ms=80.0, total_ms=250.0, cost_usd=0.001
                    ),
                    metrics_b=_side_metrics(
                        "b", "model-alpha", ttft_ms=90.0, total_ms=260.0, cost_usd=0.001
                    ),
                    eval_result=_eval_payload(
                        winner="b", faith_a=0.7, rel_a=0.7, faith_b=1.0, rel_b=0.95
                    ),
                ),
                # 4. ablation (eval_result=None; shared model must not leak)
                ArenaRun(
                    id=uuid4(),
                    session_id=target_session,
                    document_id=doc_id,
                    mode="ablation",
                    query="Q4",
                    index_a_id=idx_pc,
                    index_b_id=idx_pc,
                    model_a="model-alpha",
                    model_b="model-alpha",
                    retrieval_a=_retrieval_snapshot("parent_child"),
                    retrieval_b=_retrieval_snapshot("parent_child"),
                    response_a="A4",
                    response_b="B4",
                    metrics_a=_side_metrics(
                        "a", "model-alpha", ttft_ms=50.0, total_ms=200.0, cost_usd=0.0015
                    ),
                    metrics_b=_side_metrics(
                        "b", "model-alpha", ttft_ms=60.0, total_ms=210.0, cost_usd=0.0015
                    ),
                    eval_result=None,
                ),
                # 5. Another session's run on same document -> excluded by session filter
                ArenaRun(
                    id=uuid4(),
                    session_id=other_session,
                    document_id=doc_id,
                    mode="model_comparison",
                    query="Q5",
                    index_a_id=idx_rec,
                    index_b_id=None,
                    model_a="model-gamma",
                    model_b="model-delta",
                    retrieval_a=_retrieval_snapshot("recursive"),
                    retrieval_b=None,
                    response_a="A5",
                    response_b="B5",
                    metrics_a=_side_metrics(
                        "a", "model-gamma", ttft_ms=10.0, total_ms=100.0, cost_usd=0.5
                    ),
                    metrics_b=_side_metrics(
                        "b", "model-delta", ttft_ms=10.0, total_ms=100.0, cost_usd=0.5
                    ),
                    eval_result=None,
                ),
            ]
        )
        await db.commit()

    try:
        async with pg_session_factory() as db:
            res = await query_arena_benchmarks(
                db,
                document_id=doc_id,
                session_id=target_session,
            )

        assert res.document_id == doc_id
        assert res.total_runs == 4
        assert res.judged_runs == 3
        # Gen (0.011) + shared rerank (0.0005) + strategy reranks (0.0003 + 0.0007)
        assert res.total_cost_usd == pytest.approx(0.0125)
        assert res.mode_counts.model_comparison == 2
        assert res.mode_counts.strategy_comparison == 1
        assert res.mode_counts.ablation == 1

        # Model leaderboard strictly reflects the 2 model_comparison runs.
        assert [m.label for m in res.models] == ["model-alpha", "model-beta"]
        alpha, beta = res.models
        assert alpha.trials == 2
        assert alpha.wins == 1
        assert alpha.ties == 1
        assert alpha.losses == 0
        assert alpha.avg_ttft_ms == pytest.approx(125.0)
        assert alpha.avg_total_ms == pytest.approx(350.0)
        assert alpha.avg_faithfulness == pytest.approx(0.95)
        assert alpha.avg_relevancy == pytest.approx(0.9)
        assert alpha.total_cost_usd == pytest.approx(0.002)

        assert beta.trials == 2
        assert beta.wins == 0
        assert beta.ties == 1
        assert beta.losses == 1
        assert beta.avg_ttft_ms == pytest.approx(200.0)  # ttft_ms=None excluded from AVG
        assert beta.avg_total_ms == pytest.approx(550.0)
        assert beta.total_cost_usd == pytest.approx(0.004)

        # Strategy leaderboard reflects the 1 strategy_comparison run (with rerank cost).
        assert [s.label for s in res.strategies] == ["parent_child", "recursive"]
        pc, rec = res.strategies
        assert pc.wins == 1 and pc.losses == 0 and pc.trials == 1
        assert pc.total_cost_usd == pytest.approx(0.0017)
        assert rec.wins == 0 and rec.losses == 1 and rec.trials == 1
        assert rec.total_cost_usd == pytest.approx(0.0013)
    finally:
        async with pg_session_factory() as db:
            await db.execute(delete(Document).where(Document.id == doc_id))
            await db.commit()


async def test_query_arena_benchmarks_instructions_filter_and_legacy_null_configs(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """instructions_filter separates baseline vs prompted and treats NULL configs as baseline."""
    doc_id = uuid4()
    idx_rec = uuid4()
    sess = f"sess-inst-{uuid4().hex}"

    async with pg_session_factory() as db:
        db.add(
            Document(
                id=doc_id,
                session_id=sess,
                is_demo=False,
                filename="inst.md",
                content_type="text/markdown",
                byte_size=64,
                sha256=uuid4().hex * 2,
                raw_text="Instructions benchmark doc",
                page_map=[{"page": 1, "start_char": 0, "end_char": 26}],
                custom_instructions="Use bullets.",
            )
        )
        db.add(
            DocumentIndex(
                id=idx_rec,
                document_id=doc_id,
                strategy="recursive",
                config={"strategy": "recursive"},
                config_hash=uuid4().hex,
                status="ready",
                total_chunks=2,
                embedded_chunks=2,
            )
        )
        await db.flush()
        db.add_all(
            [
                # Legacy NULL configs -> baseline
                ArenaRun(
                    id=uuid4(),
                    session_id=sess,
                    document_id=doc_id,
                    mode="model_comparison",
                    query="Q-legacy",
                    index_a_id=idx_rec,
                    index_b_id=None,
                    model_a="model-a",
                    model_b="model-b",
                    retrieval_a=_retrieval_snapshot("recursive"),
                    retrieval_b=None,
                    response_a="A",
                    response_b="B",
                    metrics_a=_side_metrics(
                        "a", "model-a", ttft_ms=100.0, total_ms=200.0, cost_usd=0.001
                    ),
                    metrics_b=_side_metrics(
                        "b", "model-b", ttft_ms=120.0, total_ms=240.0, cost_usd=0.001
                    ),
                    config_a=None,
                    config_b=None,
                    eval_result=None,
                ),
                # Blank instructions -> baseline
                ArenaRun(
                    id=uuid4(),
                    session_id=sess,
                    document_id=doc_id,
                    mode="model_comparison",
                    query="Q-blank",
                    index_a_id=idx_rec,
                    index_b_id=None,
                    model_a="model-a",
                    model_b="model-b",
                    retrieval_a=_retrieval_snapshot("recursive"),
                    retrieval_b=None,
                    response_a="A",
                    response_b="B",
                    metrics_a=_side_metrics(
                        "a", "model-a", ttft_ms=100.0, total_ms=200.0, cost_usd=0.001
                    ),
                    metrics_b=_side_metrics(
                        "b", "model-b", ttft_ms=120.0, total_ms=240.0, cost_usd=0.001
                    ),
                    config_a={"custom_instructions": "   "},
                    config_b={"custom_instructions": ""},
                    eval_result=None,
                ),
                # Single-sided prompted ablation -> prompted
                ArenaRun(
                    id=uuid4(),
                    session_id=sess,
                    document_id=doc_id,
                    mode="ablation",
                    query="Q-prompted",
                    index_a_id=idx_rec,
                    index_b_id=idx_rec,
                    model_a="model-a",
                    model_b="model-a",
                    retrieval_a=_retrieval_snapshot("recursive"),
                    retrieval_b=None,
                    response_a="A",
                    response_b="B",
                    metrics_a=_side_metrics(
                        "a", "model-a", ttft_ms=80.0, total_ms=180.0, cost_usd=0.002
                    ),
                    metrics_b=_side_metrics(
                        "b", "model-a", ttft_ms=90.0, total_ms=190.0, cost_usd=0.002
                    ),
                    config_a={"custom_instructions": "Use bullets."},
                    config_b={"custom_instructions": None},
                    eval_result=None,
                ),
            ]
        )
        await db.commit()

    try:
        async with pg_session_factory() as db:
            all_res = await query_arena_benchmarks(
                db, document_id=doc_id, session_id=sess, instructions_filter="all"
            )
            base_res = await query_arena_benchmarks(
                db, document_id=doc_id, session_id=sess, instructions_filter="baseline"
            )
            prompted_res = await query_arena_benchmarks(
                db, document_id=doc_id, session_id=sess, instructions_filter="prompted"
            )

        assert all_res.total_runs == 3
        assert all_res.baseline_runs == 2
        assert all_res.prompted_runs == 1

        assert base_res.total_runs == 2
        assert base_res.baseline_runs == 2
        assert base_res.prompted_runs == 1
        assert base_res.mode_counts.model_comparison == 2
        assert base_res.mode_counts.ablation == 0

        assert prompted_res.total_runs == 1
        assert prompted_res.baseline_runs == 2
        assert prompted_res.prompted_runs == 1
        assert prompted_res.mode_counts.ablation == 1
        assert prompted_res.models == []
    finally:
        async with pg_session_factory() as db:
            await db.execute(delete(Document).where(Document.id == doc_id))
            await db.commit()
