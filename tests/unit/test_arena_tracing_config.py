"""Unit tests for Langfuse trace naming and full index/pipeline/judge/batch config propagation."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from chunk_me.db.models import ArenaRun
from chunk_me.schemas.arena import (
    ArenaRetrySideRequest,
    ArenaRunRead,
    ArenaStreamRequest,
    SidePipelineConfig,
)
from chunk_me.schemas.chunking import ParentChildConfig, RecursiveConfig
from chunk_me.services.arena import ArenaService
from chunk_me.services.arena.tracing import build_retry_trace_spec, build_run_trace_spec
from chunk_me.services.evaluator import ArenaEvaluator
from chunk_me.services.retrieval import RetrievalDefaults
from tests.unit.arena_fixtures import (
    FakeRetrievalService,
    FakeStreamingProvider,
    RecordingSession,
    SpyObservability,
    sample_retrieval_response,
)
from tests.unit.evaluator_fixtures import StubJudgeProvider, judge_payload


async def test_arena_langfuse_trace_names_and_full_config_propagation() -> None:
    """End-to-end ArenaService run + retry propagate index, pipeline, judge, and batch configs."""
    doc_id = uuid4()
    idx_a = uuid4()
    idx_b = uuid4()
    saved_runs: list[ArenaRun] = []

    idx_row_a = SimpleNamespace(
        id=idx_a,
        strategy="parent_child",
        config_hash="hash-pc-1",
        total_chunks=42,
        config=ParentChildConfig(
            parent_chunk_size=1200,
            parent_overlap=120,
            child_chunk_size=256,
            child_overlap=32,
            contextual_prefix=True,
            embedding_provider="gemini",
        ).model_dump(mode="json"),
    )
    idx_row_b = SimpleNamespace(
        id=idx_b,
        strategy="recursive",
        config_hash="hash-rec-2",
        total_chunks=18,
        config=RecursiveConfig(
            chunk_size=512,
            chunk_overlap=64,
            contextual_prefix=False,
            embedding_provider="openrouter",
        ).model_dump(mode="json"),
    )

    class _RichSession(RecordingSession):
        async def scalar(self, stmt: Any) -> Any:
            if "documents.filename" in str(stmt):
                return "pico-sdk.pdf"
            return saved_runs[-1] if saved_runs else None

        async def scalars(self, _stmt: Any) -> list[Any]:
            return [idx_row_a, idx_row_b]

    @asynccontextmanager
    async def _rich_session_factory() -> AsyncIterator[Any]:
        yield _RichSession(saved_runs)

    class _RichRetrieval(FakeRetrievalService):
        def retrieval_defaults(self) -> RetrievalDefaults:
            return RetrievalDefaults(
                candidate_multiplier=4,
                min_candidates=30,
                rerank_pool_multiplier=3,
                min_rerank_pool=20,
            )

    retrieval = _RichRetrieval(
        {
            idx_a: sample_retrieval_response(doc_id, idx_a, "parent_child"),
            idx_b: sample_retrieval_response(doc_id, idx_b, "recursive"),
        }
    )
    obs = SpyObservability()
    provider = FakeStreamingProvider(
        default_script=["Grounded reply [1]."], input_tokens=40, output_tokens=10
    )
    service = ArenaService(
        session_factory=_rich_session_factory,  # type: ignore[arg-type]
        retrieval_service=retrieval,  # type: ignore[arg-type]
        providers={"gemini": provider, "openrouter": provider},
        evaluator=ArenaEvaluator(
            providers={
                "openrouter": StubJudgeProvider(
                    payload=judge_payload(faithfulness=0.95, answer_relevancy=0.9)
                )
            },
            judge_model="openai/gpt-4.1-mini",
        ),
        observability=obs,
    )

    strat_cfg = SidePipelineConfig(
        retrieval_mode="hybrid_rrf",
        use_reranker=True,
        top_k=8,
        max_context_tokens=4096,
        hydrate_parents=False,
        rerank_target="parent",
        rrf_k=45,
        dense_weight=1.4,
        sparse_weight=0.7,
        fts_mode="always_or",
        fts_length_norm=True,
        strict_citations=False,
        context_order="document_order",
        include_metadata_headers=False,
        temperature=0.35,
        max_tokens=1536,
    )
    strat_req = ArenaStreamRequest(
        document_id=doc_id,
        mode="strategy_comparison",
        query="Compare PIO listings",
        index_a_id=idx_a,
        index_b_id=idx_b,
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash-lite",
        judge_model="openai/gpt-4.1-mini",
        config_a=strat_cfg,
        config_b=strat_cfg,
        batch_id="batch-abc",
        batch_index=2,
        batch_size=5,
    )
    _ = [frame async for frame in service.stream_run(strat_req, session_id="sess-lf")]

    t_strat = obs.traces[-1]
    assert t_strat.name == (
        "batch/strategy_cmp: parent_child(1200/256)+pfx vs recursive(512/64)+or"
    )
    assert {"arena", "strategy_comparison", "batch", "batch:batch-abc"}.issubset(set(t_strat.tags))
    assert t_strat.metadata["document_filename"] == "pico-sdk.pdf"
    assert t_strat.metadata["judge_model"] == "openai/gpt-4.1-mini"
    assert t_strat.metadata["batch_id"] == "batch-abc"
    assert t_strat.metadata["batch_index"] == 2
    assert t_strat.metadata["batch_size"] == 5

    # Persisted batch metadata on ArenaRun & ArenaRunRead.
    assert saved_runs[-1].batch_id == "batch-abc"
    assert saved_runs[-1].batch_index == 2
    assert saved_runs[-1].batch_size == 5
    persisted_read = ArenaRunRead.model_validate(saved_runs[-1])
    assert persisted_read.batch_id == "batch-abc"
    assert persisted_read.batch_index == 2
    assert persisted_read.batch_size == 5

    # Flattened metadata & nested input_data.
    assert t_strat.metadata["chunk_strategy_a"] == "parent_child"
    assert t_strat.metadata["parent_chunk_size_a"] == 1200
    assert t_strat.metadata["contextual_prefix_a"] is True
    assert t_strat.metadata["chunk_strategy_b"] == "recursive"
    assert t_strat.metadata["embedding_provider_b"] == "openrouter"
    assert t_strat.metadata["fts_mode_a"] == "always_or"
    assert t_strat.metadata["rrf_k_a"] == 45
    assert t_strat.metadata["rerank_pool_size_a"] == 24
    assert t_strat.input_data["index_config_a"]["config"]["parent_chunk_size"] == 1200
    assert t_strat.input_data["effective_retrieval_a"]["rerank_pool_size"] == 24

    # Child span metadata merging.
    spans_by_name = {s.name: s for s in t_strat.spans}
    gens_by_name = {g.name: g for g in t_strat.generations}
    ret_a = spans_by_name["retrieval_a"]
    assert ret_a.input_data["rrf_k"] == 45
    assert ret_a.metadata["index_id"] == str(idx_a)
    assert ret_a.metadata["contextual_prefix"] is True
    gen_a = gens_by_name["generation_a"]
    assert gen_a.input_data["temperature"] == 0.35
    assert gen_a.metadata["finish_reason"] == "stop"
    judge_span = gens_by_name["llm_judge"]
    assert judge_span.input_data["include_metadata_headers_a"] is False
    assert judge_span.metadata["judge_model"] == "openai/gpt-4.1-mini"

    # End-to-end retry_side trace context & output.
    _ = [
        frame
        async for frame in service.stream_retry_side(
            run_id=saved_runs[-1].id,
            request=ArenaRetrySideRequest(
                side="b",
                model="openai/gpt-4.1-mini",
                temperature=0.6,
                run_eval=False,
            ),
            session_id="sess-lf",
        )
    ]
    t_retry = obs.traces[-1]
    assert t_retry.name == "retry_b: gpt-4.1-mini (strategy_cmp)"
    assert t_retry.metadata["temperature_b"] == 0.6
    assert t_retry.input_data["document_filename"] == "pico-sdk.pdf"
    assert t_retry.output["side"] == "b"
    assert t_retry.output["response"] == "Grounded reply [1]."


def test_trace_spec_naming_for_model_comparison_and_ablations() -> None:
    """Pure build_run_trace_spec / build_retry_trace_spec format mode and ablation names."""
    doc_id = uuid4()
    idx_a = uuid4()
    meta_a = {
        "strategy": "parent_child",
        "config": {"parent_chunk_size": 1200, "child_chunk_size": 256, "contextual_prefix": True},
    }

    model_req = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="Compare models",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
        run_eval=False,
    )
    model_spec = build_run_trace_spec(
        run_id=uuid4(),
        request=model_req,
        model_a=model_req.model_a,
        model_b="openai/gpt-4.1-mini",
        cfg_a=SidePipelineConfig(),
        cfg_b=SidePipelineConfig(),
        index_b_id=idx_a,
        shared_retrieval=True,
        document_filename="pico-sdk.pdf",
        index_meta_a=meta_a,
        index_meta_b=None,
        effective_a={},
        effective_b={},
        active_judge=None,
    )
    assert model_spec.name == "model_cmp: gemini-3.5-flash-lite vs gpt-4.1-mini"
    assert "no_eval" in model_spec.tags
    assert model_spec.input_data["index_config_b"] is None

    rerank_req = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="Compare reranker",
        index_a_id=idx_a,
        index_b_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        config_a=SidePipelineConfig(use_reranker=True),
        config_b=SidePipelineConfig(use_reranker=False),
    )
    rerank_spec = build_run_trace_spec(
        run_id=uuid4(),
        request=rerank_req,
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash-lite",
        cfg_a=SidePipelineConfig(use_reranker=True),
        cfg_b=SidePipelineConfig(use_reranker=False),
        index_b_id=idx_a,
        shared_retrieval=False,
        document_filename="pico-sdk.pdf",
        index_meta_a=meta_a,
        index_meta_b=meta_a,
        effective_a={},
        effective_b={},
        active_judge="gemini-3.5-flash-lite",
    )
    assert rerank_spec.name == "ablation: rerank(on_vs_off) | parent_child(1200/256)+pfx"

    agg_a = SidePipelineConfig(parent_score_aggregation="rrf_bonus")
    agg_b = SidePipelineConfig(parent_score_aggregation="max")
    assert agg_a.retrieval_key() != agg_b.retrieval_key()
    agg_spec = build_run_trace_spec(
        run_id=uuid4(),
        request=rerank_req.model_copy(
            update={"config_a": agg_a, "config_b": agg_b, "run_eval": False}
        ),
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash-lite",
        cfg_a=agg_a,
        cfg_b=agg_b,
        index_b_id=idx_a,
        shared_retrieval=False,
        document_filename="pico-sdk.pdf",
        index_meta_a=meta_a,
        index_meta_b=meta_a,
        effective_a={},
        effective_b={},
        active_judge=None,
    )
    assert agg_spec.name == "ablation: parent_agg(rrf_bonus_vs_max) | parent_child(1200/256)+pfx"
    assert agg_spec.metadata["parent_score_aggregation_a"] == "rrf_bonus"
    assert agg_spec.metadata["parent_score_aggregation_b"] == "max"

    retry_spec = build_retry_trace_spec(
        run_id=uuid4(),
        document_id=doc_id,
        index_a_id=idx_a,
        index_b_id=idx_a,
        query="Compare reranker",
        mode="ablation",
        side="b",
        model_id="openai/gpt-4.1-mini",
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
        cfg_a=SidePipelineConfig(),
        cfg_b=SidePipelineConfig(temperature=0.6),
        document_filename="pico-sdk.pdf",
        index_meta_a=meta_a,
        index_meta_b=meta_a,
        effective_a={},
        effective_b={},
        should_run_eval=False,
        effective_expect_abstention=False,
        active_judge=None,
    )
    assert retry_spec.name == "retry_b: gpt-4.1-mini (ablation)"
    assert retry_spec.metadata["temperature_b"] == 0.6
    assert isinstance(retry_spec.input_data["config_b"], dict)
    assert retry_spec.input_data["config_b"]["temperature"] == 0.6
