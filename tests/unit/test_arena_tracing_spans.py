"""Unit tests for near-miss trace enrichment, generation TTFT, judge spans, and dual retrieval."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel

from chunk_me.db.models import ArenaRun
from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle
from chunk_me.schemas.arena import ArenaStreamRequest, RetrievalSnapshot, SidePipelineConfig
from chunk_me.schemas.retrieval import RetrievalTelemetry, RetrieveResponse
from chunk_me.services.arena import ArenaService
from chunk_me.services.evaluator import ArenaEvaluator
from chunk_me.services.llm.base import LLMResult, LLMStreamEvent
from tests.unit.arena_fixtures import (
    make_recording_session_factory,
    parse_sse_frames,
    sample_chunk,
)


async def test_retrieval_snapshot_backward_compatibility_and_near_miss_trace_enrichment() -> None:
    """RetrievalSnapshot defaults near_miss_chunks and Arena enriches Langfuse traces safely."""
    legacy_snapshot = RetrievalSnapshot.model_validate(
        {
            "chunks": [sample_chunk(0, "Legacy chunk").model_dump(mode="json")],
            "telemetry": {
                "embed_ms": 1.0,
                "db_search_ms": 2.0,
                "rerank_ms": 0.0,
                "total_ms": 3.0,
                "dense_candidates": 1,
                "sparse_candidates": 1,
                "fused_candidates": 1,
                "hydrated_candidates": 1,
                "reranker_enabled": False,
                "strategy": "recursive",
            },
        }
    )
    assert legacy_snapshot.near_miss_chunks == []

    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []
    top_chunk = sample_chunk(0, "Top evidence chunk.")
    miss_chunk = sample_chunk(1, "Near-miss runner-up chunk.").model_copy(
        update={"raw_rank": 2, "final_rank": 2}
    )

    class _NearMissRetrieval:
        async def retrieve(self, *_args: Any, **_kwargs: Any) -> RetrieveResponse:
            return RetrieveResponse(
                document_id=doc_id,
                index_id=idx_a,
                query="Explain near miss",
                chunks=[top_chunk],
                near_miss_chunks=[miss_chunk],
                telemetry=RetrievalTelemetry(
                    embed_ms=4.0,
                    db_search_ms=6.0,
                    rerank_ms=8.0,
                    total_ms=18.0,
                    dense_candidates=4,
                    sparse_candidates=3,
                    fused_candidates=5,
                    hydrated_candidates=5,
                    reranker_enabled=True,
                    strategy="recursive",
                ),
            )

    seen_prompts: list[str] = []

    class _PromptCheckingProvider:
        async def stream(self, *, prompt: str, **_kwargs: Any) -> AsyncIterator[LLMStreamEvent]:
            seen_prompts.append(prompt)
            yield LLMStreamEvent(delta="Grounded answer [1].")
            yield LLMStreamEvent(
                is_final=True, input_tokens=40, output_tokens=10, finish_reason="stop"
            )

    class _DetailedSpan(SpanHandle):
        def __init__(self, name: str, input_data: Any) -> None:
            super().__init__(None)
            self.name = name
            self.input_data = input_data
            self.output: Any = None
            self.metadata: dict[str, Any] | None = None

        def update(self, **kwargs: Any) -> None:
            if "output" in kwargs and kwargs["output"] is not None:
                self.output = kwargs["output"]
            if "metadata" in kwargs and kwargs["metadata"] is not None:
                self.metadata = kwargs["metadata"]

    class _DetailedTrace(TraceHandle):
        def __init__(self, input_data: Any) -> None:
            super().__init__(None, None, trace_id="trace-enriched-1")
            self.input_data = input_data
            self.output: Any = None
            self.detailed_spans: dict[str, _DetailedSpan] = {}

        def start_span(
            self,
            name: str,
            *,
            input_data: Any = None,
            metadata: dict[str, Any] | None = None,
        ) -> SpanHandle:
            _ = metadata
            span = _DetailedSpan(name, input_data)
            self.detailed_spans[name] = span
            return span

        def start_generation(
            self,
            name: str,
            *,
            model: str,
            input_data: Any = None,
            metadata: dict[str, Any] | None = None,
        ) -> SpanHandle:
            _ = (model, metadata)
            span = _DetailedSpan(name, input_data)
            self.detailed_spans[name] = span
            return span

        def update(self, **kwargs: Any) -> None:
            if "output" in kwargs and kwargs["output"] is not None:
                self.output = kwargs["output"]

    traces: list[_DetailedTrace] = []

    class _CapturingObservability(ObservabilityClient):
        def __init__(self) -> None:
            super().__init__(None)

        def start_trace(self, *, input_data: Any = None, **_kwargs: Any) -> TraceHandle:
            t = _DetailedTrace(input_data)
            traces.append(t)
            return t

    service = ArenaService(
        session_factory=make_recording_session_factory(saved_runs),
        retrieval_service=_NearMissRetrieval(),  # type: ignore[arg-type]
        providers={"gemini": _PromptCheckingProvider(), "openrouter": _PromptCheckingProvider()},
        observability=_CapturingObservability(),
    )
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="Explain near miss",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
    )

    frames = parse_sse_frames(
        "".join([frame async for frame in service.stream_run(req, session_id="sess-m8")])
    )
    ret_payload = next(p for n, p in frames if n == "retrieval")
    assert len(ret_payload["chunks"]) == 1
    assert len(ret_payload["near_miss_chunks"]) == 1
    assert ret_payload["near_miss_chunks"][0]["content"] == "Near-miss runner-up chunk."

    # Near-miss chunks must never leak into the LLM prompt.
    assert all("Near-miss runner-up chunk." not in p for p in seen_prompts)
    assert len(saved_runs) == 1
    assert len(saved_runs[0].retrieval_a["near_miss_chunks"]) == 1

    # Enriched Langfuse trace checks
    assert len(traces) == 1
    trace = traces[0]
    assert trace.input_data["query"] == "Explain near miss"
    assert trace.input_data["document_id"] == str(doc_id)
    assert trace.input_data["mode"] == "model_comparison"
    assert trace.input_data["index_a_id"] == str(idx_a)
    assert trace.input_data["index_b_id"] is None
    assert trace.input_data["model_a"] == "gemini-3.5-flash-lite"
    assert trace.input_data["model_b"] == "openai/gpt-4.1-mini"
    assert "raw_text" not in trace.input_data
    assert trace.input_data["config_a"]["top_k"] == 5
    assert trace.input_data["config_b"]["top_k"] == 5

    ret_span = trace.detailed_spans["retrieval_shared"]
    assert ret_span.output["chunk_count"] == 1
    assert ret_span.output["near_miss_count"] == 1
    assert ret_span.output["chunks"][0]["content"] == "Top evidence chunk."
    assert ret_span.output["near_miss_chunks"][0]["content"] == "Near-miss runner-up chunk."

    gen_a_span = trace.detailed_spans["generation_a"]
    assert gen_a_span.input_data["chunk_count"] == 1
    assert gen_a_span.input_data["chunk_ids"] == [str(top_chunk.chunk_id)]
    assert gen_a_span.input_data["strict_citations"] is True
    assert gen_a_span.input_data["context_order"] == "relevance"
    assert gen_a_span.input_data["include_metadata_headers"] is True
    assert "chunks" not in gen_a_span.input_data

    assert trace.output["response_a"] == "Grounded answer [1]."
    assert trace.output["response_b"] == "Grounded answer [1]."
    assert trace.output["metrics_a"]["model"] == "gemini-3.5-flash-lite"
    assert trace.output["metrics_b"]["model"] == "openai/gpt-4.1-mini"


async def test_arena_langfuse_generation_ttft_judge_generation_and_dual_retrieval_spans() -> None:
    """Verify completion_start_time, llm_judge as GENERATION, and dual retrieval spans."""
    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []

    chunk_a = sample_chunk(0, "Side A dense-only evidence.")
    miss_a = sample_chunk(1, "Side A near-miss.").model_copy(
        update={"raw_rank": 2, "final_rank": 2}
    )
    chunk_b = sample_chunk(2, "Side B hybrid+rerank evidence.")
    miss_b = sample_chunk(3, "Side B near-miss.").model_copy(
        update={"raw_rank": 2, "final_rank": 2}
    )

    class _ModeAwareRetrieval:
        async def retrieve(
            self,
            _session: Any,
            *,
            retrieval_mode: str,
            use_reranker: bool,
            **_kwargs: Any,
        ) -> RetrieveResponse:
            is_a = retrieval_mode == "dense_only" and not use_reranker
            return RetrieveResponse(
                document_id=doc_id,
                index_id=idx_a,
                query="Compare retrieval configs",
                chunks=[chunk_a if is_a else chunk_b],
                near_miss_chunks=[miss_a if is_a else miss_b],
                telemetry=RetrievalTelemetry(
                    embed_ms=2.0,
                    db_search_ms=5.0,
                    rerank_ms=0.0 if is_a else 7.5,
                    total_ms=7.0 if is_a else 14.5,
                    dense_candidates=3,
                    sparse_candidates=0 if is_a else 2,
                    fused_candidates=3 if is_a else 4,
                    hydrated_candidates=3 if is_a else 4,
                    reranker_enabled=use_reranker,
                    strategy="recursive",
                    retrieval_mode=retrieval_mode,  # type: ignore[arg-type]
                ),
            )

    class _StreamingProvider:
        async def stream(self, **_kwargs: Any) -> AsyncIterator[LLMStreamEvent]:
            yield LLMStreamEvent(delta="Answer [1].")
            yield LLMStreamEvent(
                is_final=True, input_tokens=50, output_tokens=12, finish_reason="stop"
            )

    class _StubJudgeLLM:
        async def generate_structured[T: BaseModel](
            self,
            *,
            prompt: str,
            system_prompt: str,
            response_model: type[T],
            model: str | None = None,
            temperature: float = 0.0,
        ) -> LLMResult[T]:
            _ = (system_prompt, temperature)
            is_b = "(Side B" in prompt
            parsed = response_model.model_validate(
                {
                    "abstention": "none",
                    "unsupported_claims": [],
                    "missing_details": [],
                    "notes": "Grounded.",
                    "faithfulness": 0.96 if is_b else 0.85,
                    "answer_relevancy": 0.95 if is_b else 0.82,
                    "citation_accuracy": 1.0,
                }
            )
            return LLMResult(
                parsed=parsed,
                raw_text=parsed.model_dump_json(),
                model=model or "gemini-3.5-flash-lite",
                input_tokens=210,
                output_tokens=45,
            )

    class _ObsRecorder(SpanHandle):
        def __init__(self, obs_type: str, name: str, model: str | None, input_data: Any) -> None:
            super().__init__(None)
            self.obs_type = obs_type
            self.name = name
            self.model = model
            self.input_data = input_data
            self.output: Any = None
            self.metadata: dict[str, Any] | None = None
            self.completion_start_time: datetime | None = None
            self.usage_details: dict[str, int] | None = None
            self.cost_details: dict[str, float] | None = None
            self.ended = False

        def update(self, **kwargs: Any) -> None:
            if kwargs.get("output") is not None:
                self.output = kwargs["output"]
            if kwargs.get("metadata") is not None:
                self.metadata = kwargs["metadata"]
            if kwargs.get("model") is not None:
                self.model = kwargs["model"]
            if kwargs.get("completion_start_time") is not None:
                self.completion_start_time = kwargs["completion_start_time"]
            if kwargs.get("usage_details") is not None:
                self.usage_details = kwargs["usage_details"]
            if kwargs.get("cost_details") is not None:
                self.cost_details = kwargs["cost_details"]

        def end(self) -> None:
            self.ended = True

    class _TraceRecorder(TraceHandle):
        def __init__(self) -> None:
            super().__init__(None, None, trace_id="trace-ablation-obs-1")
            self.observations: dict[str, _ObsRecorder] = {}

        def start_span(
            self,
            name: str,
            *,
            input_data: Any = None,
            metadata: dict[str, Any] | None = None,
        ) -> SpanHandle:
            _ = metadata
            rec = _ObsRecorder("SPAN", name, None, input_data)
            self.observations[name] = rec
            return rec

        def start_generation(
            self,
            name: str,
            *,
            model: str,
            input_data: Any = None,
            metadata: dict[str, Any] | None = None,
        ) -> SpanHandle:
            _ = metadata
            rec = _ObsRecorder("GENERATION", name, model, input_data)
            self.observations[name] = rec
            return rec

    recorder = _TraceRecorder()

    class _ObsClient(ObservabilityClient):
        def __init__(self) -> None:
            super().__init__(None)

        def start_trace(self, **_kwargs: Any) -> TraceHandle:
            return recorder

    service = ArenaService(
        session_factory=make_recording_session_factory(saved_runs),
        retrieval_service=_ModeAwareRetrieval(),  # type: ignore[arg-type]
        providers={"gemini": _StreamingProvider()},
        evaluator=ArenaEvaluator(llm_provider=_StubJudgeLLM()),
        observability=_ObsClient(),
    )
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="Compare retrieval configs",
        index_a_id=idx_a,
        index_b_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash-lite",
        config_a=SidePipelineConfig(retrieval_mode="dense_only", use_reranker=False),
        config_b=SidePipelineConfig(retrieval_mode="hybrid_rrf", use_reranker=True),
    )

    _ = [frame async for frame in service.stream_run(req, session_id="sess-obs")]

    # 1. Separate retrieval_a and retrieval_b spans (no retrieval_shared)
    assert "retrieval_shared" not in recorder.observations
    ret_a = recorder.observations["retrieval_a"]
    ret_b = recorder.observations["retrieval_b"]
    assert ret_a.obs_type == "SPAN" and ret_a.ended
    assert ret_b.obs_type == "SPAN" and ret_b.ended
    assert ret_a.input_data["retrieval_mode"] == "dense_only"
    assert ret_a.input_data["use_reranker"] is False
    assert ret_b.input_data["retrieval_mode"] == "hybrid_rrf"
    assert ret_b.input_data["use_reranker"] is True
    assert ret_a.output["chunks"][0]["content"] == "Side A dense-only evidence."
    assert ret_a.output["near_miss_chunks"][0]["content"] == "Side A near-miss."
    assert ret_b.output["chunks"][0]["content"] == "Side B hybrid+rerank evidence."
    assert ret_b.output["near_miss_chunks"][0]["content"] == "Side B near-miss."
    assert ret_a.metadata is not None and ret_a.metadata["reranker_enabled"] is False
    assert ret_b.metadata is not None and ret_b.metadata["reranker_enabled"] is True

    # 2. Native completion_start_time & full usage_details on generation_a and generation_b
    for side in ("generation_a", "generation_b"):
        gen = recorder.observations[side]
        assert gen.obs_type == "GENERATION"
        assert gen.ended
        assert gen.completion_start_time is not None
        assert gen.completion_start_time.tzinfo == UTC
        assert gen.usage_details == {"input": 50, "output": 12, "total": 62}

    # 3. llm_judge logged as GENERATION with model, usage, cost, and grounding refs
    judge = recorder.observations["llm_judge"]
    assert judge.obs_type == "GENERATION"
    assert judge.ended
    assert judge.model == "gemini-3.5-flash-lite"
    assert judge.input_data["chunk_ids_a"] == [str(chunk_a.chunk_id)]
    assert judge.input_data["chunk_ids_b"] == [str(chunk_b.chunk_id)]
    assert judge.input_data["strict_citations"] is True
    assert judge.input_data["rubric"] == "standard"
    assert judge.usage_details == {"input": 420, "output": 90, "total": 510}
    assert judge.cost_details is not None and judge.cost_details["total"] > 0.0
