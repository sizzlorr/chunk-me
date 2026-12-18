"""Unit tests for M19 deterministic analysis, Recall@K, latency, and 5-bucket classifier."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from chunk_me.bench.analysis import (
    analyze_experiment,
    build_report_entry,
    classify_benchmark_side,
    compute_percentile,
    compute_retrieval_ground_truth,
)
from chunk_me.bench.schemas import BenchmarkQuestion, ExperimentConfig, QuestionSet
from chunk_me.schemas.arena import ArenaRunRead, RetrievalSnapshot, SideMetrics
from chunk_me.schemas.evals import ArenaEvalResult, CitationCheckResult, EvalRubric, SideEvalScore
from chunk_me.schemas.retrieval import RetrievalTelemetry, RetrievedChunk


def _chunk(
    *,
    idx: int,
    content: str,
    page: int | None,
    raw_rank: int,
    final_rank: int,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid4(),
        source_chunk_id=uuid4(),
        chunk_level="standard",
        chunk_index=idx,
        content=content,
        token_count=40,
        page_number=page,
        section_path="Section 1",
        rrf_score=0.05,
        rerank_score=0.8,
        raw_rank=raw_rank,
        final_rank=final_rank,
    )


def _snapshot(
    *,
    chunks: list[RetrievedChunk],
    near_misses: list[RetrievedChunk] | None = None,
    reranker_enabled: bool = True,
    embed_ms: float = 12.0,
    db_search_ms: float = 8.0,
    rerank_ms: float = 15.0,
    rerank_cost_usd: float = 0.0,
) -> RetrievalSnapshot:
    return RetrievalSnapshot(
        chunks=chunks,
        near_miss_chunks=near_misses or [],
        telemetry=RetrievalTelemetry(
            embed_ms=embed_ms,
            db_search_ms=db_search_ms,
            rerank_ms=rerank_ms,
            total_ms=embed_ms + db_search_ms + rerank_ms,
            dense_candidates=10,
            sparse_candidates=5,
            fused_candidates=12,
            hydrated_candidates=len(chunks),
            reranker_enabled=reranker_enabled,
            rerank_cost_usd=rerank_cost_usd,
            strategy="recursive",
        ),
    )


def _eval_result(
    *,
    faith_a: float,
    rel_a: float,
    faith_b: float,
    rel_b: float,
    winner: str = "b",
    rubric: EvalRubric = "standard",
    abstained_a: bool | None = None,
    abstained_b: bool | None = None,
    invalid_a: list[int] | None = None,
) -> ArenaEvalResult:
    return ArenaEvalResult(
        side_a=SideEvalScore(
            faithfulness=faith_a,
            answer_relevancy=rel_a,
            citation_accuracy=0.0 if invalid_a else 1.0,
            notes="Side A notes",
            citation_check=CitationCheckResult(
                cited_indices=[1],
                valid_indices=[] if invalid_a else [1],
                invalid_indices=invalid_a or [],
                total_citations=1,
                has_citations=True,
                syntax_accuracy=0.0 if invalid_a else 1.0,
            ),
            abstained=abstained_a,
        ),
        side_b=SideEvalScore(
            faithfulness=faith_b,
            answer_relevancy=rel_b,
            citation_accuracy=1.0,
            notes="Side B notes",
            citation_check=CitationCheckResult(
                cited_indices=[1],
                valid_indices=[1],
                invalid_indices=[],
                total_citations=1,
                has_citations=True,
                syntax_accuracy=1.0,
            ),
            abstained=abstained_b,
        ),
        winner=winner,  # type: ignore[arg-type]
        reasoning="Comparison reasoning.",
        judge_model="gemini-3.5-flash-lite",
        eval_ms=250.0,
        rubric=rubric,
    )


def _arena_run(
    *,
    doc_id: UUID,
    idx_a: UUID,
    idx_b: UUID,
    query: str,
    retrieval_a: RetrievalSnapshot,
    retrieval_b: RetrievalSnapshot | None,
    eval_result: ArenaEvalResult,
    cost_a: float = 0.001,
    cost_b: float = 0.002,
    ttft_a: float = 100.0,
    ttft_b: float = 150.0,
    total_a: float = 500.0,
    total_b: float = 700.0,
) -> ArenaRunRead:
    return ArenaRunRead(
        id=uuid4(),
        document_id=doc_id,
        mode="strategy_comparison",
        query=query,
        index_a_id=idx_a,
        index_b_id=idx_b,
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash-lite",
        retrieval_a=retrieval_a,
        retrieval_b=retrieval_b,
        response_a="Answer A [1]",
        response_b="Answer B [1]",
        metrics_a=SideMetrics(
            side="a",
            model="gemini-3.5-flash-lite",
            ttft_ms=ttft_a,
            total_ms=total_a,
            input_tokens=1000,
            output_tokens=100,
            cost_usd=cost_a,
        ),
        metrics_b=SideMetrics(
            side="b",
            model="gemini-3.5-flash-lite",
            ttft_ms=ttft_b,
            total_ms=total_b,
            input_tokens=1000,
            output_tokens=120,
            cost_usd=cost_b,
        ),
        eval_result=eval_result,
        created_at=datetime.now(tz=UTC),
    )


def test_percentile_and_retrieval_ground_truth() -> None:
    assert compute_percentile([], 50.0) is None
    assert compute_percentile([42.0], 95.0) == 42.0
    assert compute_percentile([10.0, 20.0, 30.0, 40.0], 50.0) == 25.0
    assert compute_percentile([10.0, 20.0, 30.0, 40.0], 95.0) == 38.5

    chunks = [
        _chunk(idx=0, content="SLA uptime is 99.95% annually.", page=4, raw_rank=1, final_rank=1)
    ]
    assert compute_retrieval_ground_truth(chunks, [], []) == (None, None)
    assert compute_retrieval_ground_truth(chunks, [4, 9], ["99.95%", "missing"]) == (True, 0.5)
    assert compute_retrieval_ground_truth(chunks, [12], ["not present"]) == (False, 0.0)


def test_all_five_failure_buckets_classified() -> None:
    config = ExperimentConfig.model_validate(
        {
            "shared": {
                "slug": "classifier-test",
                "title": "Classifier Test",
                "document": {"document_id": str(uuid4())},
                "indexes": {
                    "baseline": {"strategy": "recursive"},
                    "treatment": {"strategy": "parent_child"},
                },
                "baseline_index": "baseline",
                "model": "gemini-3.5-flash-lite",
            },
            "batches": [
                {
                    "id": "b1",
                    "label": "Baseline vs Treatment",
                    "mode": "strategy_comparison",
                    "side_a": {"label": "Baseline", "index": "baseline", "is_baseline": True},
                    "side_b": {"label": "Treatment", "index": "treatment"},
                }
            ],
        }
    )
    resolved = config.resolve_batch("b1")
    doc_id, idx_a, idx_b = uuid4(), uuid4(), uuid4()
    good_snap = _snapshot(
        chunks=[_chunk(idx=0, content="Exact fact 42", page=5, raw_rank=1, final_rank=1)]
    )

    # 1. reranker_demotion: relevant chunk was raw_rank <= top_k (1) and fell into near_misses
    q_demotion = BenchmarkQuestion(
        id="q_demote",
        question="What is the exact fact?",
        category="fact_lookup",
        expected_pages=[5],
        expected_facts=["Exact fact 42"],
    )
    demote_snap = _snapshot(
        chunks=[_chunk(idx=1, content="Unrelated text", page=1, raw_rank=2, final_rank=1)],
        near_misses=[_chunk(idx=0, content="Exact fact 42", page=5, raw_rank=1, final_rank=2)],
        reranker_enabled=True,
    )
    entry_demote = build_report_entry(
        _arena_run(
            doc_id=doc_id,
            idx_a=idx_a,
            idx_b=idx_b,
            query=q_demotion.question,
            retrieval_a=demote_snap,
            retrieval_b=good_snap,
            eval_result=_eval_result(faith_a=0.9, rel_a=0.2, faith_b=0.95, rel_b=0.95),
        ),
        resolved_batch=resolved,
        question=q_demotion,
    )
    assert classify_benchmark_side(entry_demote, "a") == "reranker_demotion"
    assert classify_benchmark_side(entry_demote, "b") is None

    # 2. cutoff_miss: relevant chunk in near_misses with raw_rank > top_k
    cutoff_snap = _snapshot(
        chunks=[_chunk(idx=1, content="Unrelated text", page=1, raw_rank=1, final_rank=1)],
        near_misses=[_chunk(idx=0, content="Exact fact 42", page=5, raw_rank=3, final_rank=2)],
        reranker_enabled=True,
    )
    entry_cutoff = build_report_entry(
        _arena_run(
            doc_id=doc_id,
            idx_a=idx_a,
            idx_b=idx_b,
            query=q_demotion.question,
            retrieval_a=cutoff_snap,
            retrieval_b=good_snap,
            eval_result=_eval_result(faith_a=0.9, rel_a=0.3, faith_b=0.95, rel_b=0.95),
        ),
        resolved_batch=resolved,
        question=q_demotion,
    )
    assert classify_benchmark_side(entry_cutoff, "a") == "cutoff_miss"

    # 3. retrieval_or_chunking_miss: relevant evidence absent from both chunks and near_misses
    miss_snap = _snapshot(
        chunks=[_chunk(idx=1, content="Unrelated text", page=1, raw_rank=1, final_rank=1)],
        near_misses=[],
    )
    entry_miss = build_report_entry(
        _arena_run(
            doc_id=doc_id,
            idx_a=idx_a,
            idx_b=idx_b,
            query=q_demotion.question,
            retrieval_a=miss_snap,
            retrieval_b=good_snap,
            eval_result=_eval_result(faith_a=0.9, rel_a=0.2, faith_b=0.95, rel_b=0.95),
        ),
        resolved_batch=resolved,
        question=q_demotion,
    )
    assert classify_benchmark_side(entry_miss, "a") == "retrieval_or_chunking_miss"

    # 4. synthesis_or_citation_error: evidence delivered, yet invalid citations / low faithfulness
    entry_synth = build_report_entry(
        _arena_run(
            doc_id=doc_id,
            idx_a=idx_a,
            idx_b=idx_b,
            query=q_demotion.question,
            retrieval_a=good_snap,
            retrieval_b=good_snap,
            eval_result=_eval_result(
                faith_a=0.4,
                rel_a=0.8,
                faith_b=0.95,
                rel_b=0.95,
                invalid_a=[9],
            ),
        ),
        resolved_batch=resolved,
        question=q_demotion,
    )
    assert classify_benchmark_side(entry_synth, "a") == "synthesis_or_citation_error"

    # 5. abstention_error: hallucinated answer on abstention_probe
    q_abs = BenchmarkQuestion(
        id="q_abs",
        question="What is the CEO salary in 2099?",
        category="abstention_probe",
        expect_abstention=True,
    )
    entry_abs = build_report_entry(
        _arena_run(
            doc_id=doc_id,
            idx_a=idx_a,
            idx_b=idx_b,
            query=q_abs.question,
            retrieval_a=miss_snap,
            retrieval_b=miss_snap,
            eval_result=_eval_result(
                faith_a=0.2,
                rel_a=0.1,
                faith_b=1.0,
                rel_b=1.0,
                rubric="abstention",
                abstained_a=False,
                abstained_b=True,
            ),
        ),
        resolved_batch=resolved,
        question=q_abs,
    )
    assert classify_benchmark_side(entry_abs, "a") == "abstention_error"
    assert classify_benchmark_side(entry_abs, "b") is None


def test_analyze_experiment_splits_answerable_abstention_latency_and_cost() -> None:
    doc_id, idx_a, idx_b = uuid4(), uuid4(), uuid4()
    config = ExperimentConfig.model_validate(
        {
            "shared": {
                "slug": "rollup-test",
                "title": "Rollup Test",
                "document": {"document_id": str(doc_id)},
                "indexes": {
                    "baseline": {"strategy": "recursive"},
                    "treatment": {"strategy": "markdown"},
                },
                "baseline_index": "baseline",
                "model": "gemini-3.5-flash-lite",
            },
            "batches": [
                {
                    "id": "b1",
                    "label": "Recursive Baseline vs Markdown",
                    "mode": "strategy_comparison",
                    "side_a": {"label": "Baseline", "index": "baseline", "is_baseline": True},
                    "side_b": {"label": "Markdown", "index": "treatment"},
                }
            ],
        }
    )
    q1 = BenchmarkQuestion(
        id="q1",
        question="What is the retry limit?",
        category="fact_lookup",
        expected_pages=[2],
        expected_facts=["5 retries"],
    )
    q2 = BenchmarkQuestion(
        id="q2",
        question="What is the price of coffee in Antarctica?",
        category="abstention_probe",
        expect_abstention=True,
    )
    qset = QuestionSet(questions=[q1, q2])

    snap_a1 = _snapshot(
        chunks=[_chunk(idx=0, content="Unrelated", page=1, raw_rank=1, final_rank=1)],
        near_misses=[],
        embed_ms=10.0,
        db_search_ms=5.0,
        rerank_ms=15.0,
        rerank_cost_usd=0.0005,
    )
    snap_b1 = _snapshot(
        chunks=[_chunk(idx=0, content="Default is 5 retries.", page=2, raw_rank=1, final_rank=1)],
        near_misses=[],
        embed_ms=12.0,
        db_search_ms=6.0,
        rerank_ms=20.0,
        rerank_cost_usd=0.0005,
    )
    run1 = _arena_run(
        doc_id=doc_id,
        idx_a=idx_a,
        idx_b=idx_b,
        query=q1.question,
        retrieval_a=snap_a1,
        retrieval_b=snap_b1,
        eval_result=_eval_result(faith_a=0.9, rel_a=0.4, faith_b=1.0, rel_b=1.0, winner="b"),
        cost_a=0.001,
        cost_b=0.002,
        ttft_a=100.0,
        ttft_b=200.0,
        total_a=400.0,
        total_b=600.0,
    )

    run2 = _arena_run(
        doc_id=doc_id,
        idx_a=idx_a,
        idx_b=idx_b,
        query=q2.question,
        retrieval_a=snap_a1,
        retrieval_b=snap_b1,
        eval_result=_eval_result(
            faith_a=0.3,
            rel_a=0.2,
            faith_b=1.0,
            rel_b=1.0,
            winner="b",
            rubric="abstention",
            abstained_a=False,
            abstained_b=True,
        ),
        cost_a=0.001,
        cost_b=0.001,
        ttft_a=120.0,
        ttft_b=240.0,
        total_a=500.0,
        total_b=800.0,
    )

    summary = analyze_experiment(config, qset, {"b1": [("q1", run1), ("q2", run2)]})
    assert summary.total_runs == 2
    # (0.001 + 0.002 + 0.0005 + 0.0005) + (0.001 + 0.001 + 0.0005 + 0.0005)
    assert summary.total_cost_usd == 0.007

    batch = summary.batches[0]
    assert batch.answerable.query_count == 1
    assert batch.answerable.wins_b == 1
    assert batch.answerable.hit_at_k_a == 0.0
    assert batch.answerable.hit_at_k_b == 1.0
    assert batch.answerable.recall_at_k_b == 1.0

    assert batch.abstention.query_count == 1
    assert batch.abstention.pass_rate_a == 0.0
    assert batch.abstention.pass_rate_b == 1.0

    assert batch.latency_a.ttft_ms.p50_ms == 110.0
    assert batch.latency_b.total_ms.p50_ms == 700.0

    assert batch.failure_taxonomy.side_a.retrieval_or_chunking_miss == 1
    assert batch.failure_taxonomy.side_a.abstention_error == 1
    assert batch.failure_taxonomy.side_b.total_failures == 0
    assert len(summary.top_failure_slices) == 2
    assert summary.top_failure_slices[0].side == "a"
