"""Unit tests for Langfuse trace naming and full index/pipeline/judge/batch config propagation."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from pydantic import BaseModel

from chunk_me.db.models import ArenaRun
from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle
from chunk_me.schemas.arena import (
    ArenaRetrySideRequest,
    ArenaStreamRequest,
    SidePipelineConfig,
)
from chunk_me.schemas.chunking import ParentChildConfig, RecursiveConfig
from chunk_me.schemas.retrieval import RetrievalTelemetry, RetrieveResponse
from chunk_me.services.arena import ArenaService
from chunk_me.services.evaluator import ArenaEvaluator
from chunk_me.services.llm.base import LLMResult, LLMStreamEvent
from tests.unit.arena_fixtures import RecordingSession, sample_chunk


async def test_arena_langfuse_trace_names_and_full_config_propagation() -> None:
    """Arena traces use descriptive names and forward index, pipeline, judge, and batch configs."""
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
            sql_str = str(stmt)
            if "documents.filename" in sql_str:
                return "pico-sdk.pdf"
            if saved_runs:
                return saved_runs[-1]
            return None

        async def scalars(self, _stmt: Any) -> list[Any]:
            return [idx_row_a, idx_row_b]

    def _make_rich_session_factory() -> Any:
        @asynccontextmanager
        async def _ctx() -> AsyncIterator[Any]:
            yield _RichSession(saved_runs)

        return _ctx

    class _RetrievalStub:
        def retrieval_defaults(self) -> Any:
            from chunk_me.services.retrieval import RetrievalDefaults

            return RetrievalDefaults(
                candidate_multiplier=4,
                min_candidates=30,
                rerank_pool_multiplier=3,
                min_rerank_pool=20,
            )

        async def retrieve(self, *_args: Any, **kwargs: Any) -> RetrieveResponse:
            target_idx = kwargs["index_id"]
            strat = "parent_child" if target_idx == idx_a else "recursive"
            return RetrieveResponse(
                document_id=doc_id,
                index_id=target_idx,
                query=kwargs["query"],
                chunks=[sample_chunk(0, f"Chunk from {strat}.")],
                near_miss_chunks=[],
                telemetry=RetrievalTelemetry(
                    embed_ms=4.0,
                    db_search_ms=6.0,
                    rerank_ms=5.0,
                    total_ms=15.0,
                    dense_candidates=20,
                    sparse_candidates=12,
                    fused_candidates=24,
                    hydrated_candidates=5,
                    reranker_enabled=bool(kwargs.get("use_reranker", True)),
                    strategy=strat,
                ),
            )

    class _StreamStub:
        async def stream(self, **_kwargs: Any) -> AsyncIterator[LLMStreamEvent]:
            yield LLMStreamEvent(delta="Grounded reply [1].")
            yield LLMStreamEvent(
                is_final=True, input_tokens=40, output_tokens=10, finish_reason="stop"
            )

    class _JudgeStub:
        async def generate_structured[T: BaseModel](
            self,
            *,
            response_model: type[T],
            **_kwargs: Any,
        ) -> LLMResult[T]:
            payload = {
                "is_abstention": False,
                "unsupported_claims": [],
                "missing_details": [],
                "notes": "Grounded.",
                "faithfulness": 0.95,
                "answer_relevancy": 0.9,
                "citation_accuracy": 1.0,
            }
            return LLMResult(
                parsed=response_model.model_validate(payload),
                raw_text=json.dumps(payload),
                model="openai/gpt-4.1-mini",
                input_tokens=100,
                output_tokens=30,
            )

    class _SpySpan(SpanHandle):
        def __init__(
            self,
            name: str,
            *,
            input_data: Any = None,
            metadata: dict[str, Any] | None = None,
        ) -> None:
            super().__init__(None)
            self.name = name
            self.input_data = input_data
            self.metadata = dict(metadata) if metadata is not None else None
            self.output: Any = None

        def update(self, **kwargs: Any) -> None:
            if kwargs.get("metadata") is not None:
                self.metadata = dict(kwargs["metadata"])
            if "output" in kwargs:
                self.output = kwargs["output"]

    class _SpyTrace(TraceHandle):
        def __init__(
            self,
            *,
            name: str,
            tags: list[str] | None,
            metadata: dict[str, Any] | None,
            input_data: Any,
        ) -> None:
            super().__init__(None, None, trace_id=f"trace-{len(captured_traces) + 1}")
            self.name = name
            self.tags = list(tags) if tags is not None else []
            self.metadata = dict(metadata) if metadata is not None else {}
            self.input_data = input_data
            self.output: Any = None
            self.spans: dict[str, _SpySpan] = {}

        def start_span(
            self,
            name: str,
            *,
            input_data: Any = None,
            metadata: dict[str, Any] | None = None,
        ) -> SpanHandle:
            span = _SpySpan(name, input_data=input_data, metadata=metadata)
            self.spans[name] = span
            return span

        def start_generation(
            self,
            name: str,
            *,
            model: str,
            input_data: Any = None,
            metadata: dict[str, Any] | None = None,
        ) -> SpanHandle:
            _ = model
            span = _SpySpan(name, input_data=input_data, metadata=metadata)
            self.spans[name] = span
            return span

        def update(self, **kwargs: Any) -> None:
            if "output" in kwargs:
                self.output = kwargs["output"]

    captured_traces: list[_SpyTrace] = []

    class _SpyObservability(ObservabilityClient):
        def __init__(self) -> None:
            super().__init__(None)

        def start_trace(
            self,
            *,
            name: str,
            tags: list[str] | None = None,
            metadata: dict[str, Any] | None = None,
            input_data: Any = None,
            **_kwargs: Any,
        ) -> TraceHandle:
            trace = _SpyTrace(name=name, tags=tags, metadata=metadata, input_data=input_data)
            captured_traces.append(trace)
            return trace

    service = ArenaService(
        session_factory=_make_rich_session_factory(),
        retrieval_service=_RetrievalStub(),  # type: ignore[arg-type]
        providers={"gemini": _StreamStub(), "openrouter": _StreamStub()},
        evaluator=ArenaEvaluator(
            providers={"openrouter": _JudgeStub()},
            judge_model="openai/gpt-4.1-mini",
        ),
        observability=_SpyObservability(),
    )

    # 1. Strategy comparison + Batch context + custom SidePipelineConfig knobs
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

    t_strat = captured_traces[-1]
    assert t_strat.name == (
        "batch/strategy_cmp: parent_child(1200/256)+pfx vs recursive(512/64)+or"
    )
    assert {"arena", "strategy_comparison", "batch", "batch:batch-abc"}.issubset(set(t_strat.tags))
    assert t_strat.metadata["document_filename"] == "pico-sdk.pdf"
    assert t_strat.metadata["judge_model"] == "openai/gpt-4.1-mini"
    assert t_strat.metadata["batch_id"] == "batch-abc"
    assert t_strat.metadata["batch_index"] == 2
    assert t_strat.metadata["batch_size"] == 5
    # Chunking configs flattened into filterable scalar metadata
    assert t_strat.metadata["chunk_strategy_a"] == "parent_child"
    assert t_strat.metadata["parent_chunk_size_a"] == 1200
    assert t_strat.metadata["child_chunk_size_a"] == 256
    assert t_strat.metadata["contextual_prefix_a"] is True
    assert t_strat.metadata["embedding_provider_a"] == "gemini"
    assert t_strat.metadata["chunk_strategy_b"] == "recursive"
    assert t_strat.metadata["chunk_size_b"] == 512
    assert t_strat.metadata["embedding_provider_b"] == "openrouter"
    # SidePipelineConfig + resolved auto fields in metadata
    assert t_strat.metadata["fts_mode_a"] == "always_or"
    assert t_strat.metadata["fts_length_norm_a"] is True
    assert t_strat.metadata["rrf_k_a"] == 45
    assert t_strat.metadata["dense_weight_a"] == 1.4
    assert t_strat.metadata["sparse_weight_a"] == 0.7
    assert t_strat.metadata["max_context_tokens_a"] == 4096
    assert t_strat.metadata["hydrate_parents_a"] is False
    assert t_strat.metadata["rerank_target_a"] == "parent"
    assert t_strat.metadata["context_order_a"] == "document_order"
    assert t_strat.metadata["strict_citations_a"] is False
    assert t_strat.metadata["include_metadata_headers_a"] is False
    assert t_strat.metadata["temperature_a"] == 0.35
    assert t_strat.metadata["max_tokens_a"] == 1536
    assert t_strat.metadata["candidate_multiplier_a"] == 4
    assert t_strat.metadata["min_candidates_a"] == 30
    assert t_strat.metadata["rerank_pool_size_a"] == 24  # max(8 * 3, 20)
    # Full nested configs in input_data
    assert t_strat.input_data["index_config_a"]["config"]["parent_chunk_size"] == 1200
    assert t_strat.input_data["index_config_b"]["config"]["embedding_provider"] == "openrouter"
    assert t_strat.input_data["effective_retrieval_a"]["rerank_pool_size"] == 24
    # Child span metadata merging
    ret_a = t_strat.spans["retrieval_a"]
    assert ret_a.input_data["rrf_k"] == 45
    assert ret_a.input_data["index_config"]["strategy"] == "parent_child"
    assert ret_a.metadata is not None
    assert ret_a.metadata["index_id"] == str(idx_a)
    assert ret_a.metadata["contextual_prefix"] is True
    assert ret_a.metadata["total_ms"] == 15.0

    gen_a = t_strat.spans["generation_a"]
    assert gen_a.input_data["temperature"] == 0.35
    assert gen_a.input_data["max_tokens"] == 1536
    assert gen_a.metadata is not None
    assert gen_a.metadata["temperature"] == 0.35
    assert gen_a.metadata["max_tokens"] == 1536
    assert gen_a.metadata["finish_reason"] == "stop"

    judge_span = t_strat.spans["llm_judge"]
    assert judge_span.input_data["include_metadata_headers_a"] is False
    assert judge_span.metadata is not None
    assert judge_span.metadata["judge_model"] == "openai/gpt-4.1-mini"

    # 2. Model comparison trace name
    model_req = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="Compare models",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
        run_eval=False,
    )
    _ = [frame async for frame in service.stream_run(model_req, session_id="sess-lf")]
    t_model = captured_traces[-1]
    assert t_model.name == "model_cmp: gemini-3.5-flash-lite vs gpt-4.1-mini"
    assert "no_eval" in t_model.tags
    assert t_model.input_data["index_config_b"] is None

    # 3. Ablation trace name
    ablation_req = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="Compare reranker",
        index_a_id=idx_a,
        index_b_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash-lite",
        config_a=SidePipelineConfig(use_reranker=True),
        config_b=SidePipelineConfig(use_reranker=False),
    )
    _ = [frame async for frame in service.stream_run(ablation_req, session_id="sess-lf")]
    t_ablation = captured_traces[-1]
    assert t_ablation.name == "ablation: rerank(on_vs_off) | parent_child(1200/256)+pfx"

    # 4. Retry trace name, config context, and output
    last_run = saved_runs[-1]
    _ = [
        frame
        async for frame in service.stream_retry_side(
            run_id=last_run.id,
            request=ArenaRetrySideRequest(
                side="b",
                model="openai/gpt-4.1-mini",
                temperature=0.6,
                run_eval=False,
            ),
            session_id="sess-lf",
        )
    ]
    t_retry = captured_traces[-1]
    assert t_retry.name == "retry_b: gpt-4.1-mini (ablation)"
    assert t_retry.metadata["temperature_b"] == 0.6
    assert t_retry.metadata["chunk_strategy_a"] == "parent_child"
    assert t_retry.input_data["document_filename"] == "pico-sdk.pdf"
    assert t_retry.input_data["config_b"]["temperature"] == 0.6
    assert t_retry.output is not None
    assert t_retry.output["side"] == "b"
    assert t_retry.output["model"] == "openai/gpt-4.1-mini"
    assert t_retry.output["response"] == "Grounded reply [1]."

    # 5. parent_score_aggregation ablation splits retrieval_key, trace name, and metadata
    agg_cfg_a = SidePipelineConfig(parent_score_aggregation="rrf_bonus")
    agg_cfg_b = SidePipelineConfig(parent_score_aggregation="max")
    assert agg_cfg_a.retrieval_key() != agg_cfg_b.retrieval_key()
    agg_req = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="Compare parent aggregation",
        index_a_id=idx_a,
        index_b_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash-lite",
        config_a=agg_cfg_a,
        config_b=agg_cfg_b,
        run_eval=False,
    )
    _ = [frame async for frame in service.stream_run(agg_req, session_id="sess-lf")]
    t_agg = captured_traces[-1]
    assert t_agg.name == "ablation: parent_agg(rrf_bonus_vs_max) | parent_child(1200/256)+pfx"
    assert t_agg.metadata["parent_score_aggregation_a"] == "rrf_bonus"
    assert t_agg.metadata["parent_score_aggregation_b"] == "max"
    assert t_agg.spans["retrieval_a"].input_data["parent_score_aggregation"] == "rrf_bonus"
    assert t_agg.spans["retrieval_b"].input_data["parent_score_aggregation"] == "max"
