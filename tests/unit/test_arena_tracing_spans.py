"""Unit tests for near-miss trace enrichment, generation TTFT, judge spans, and dual retrieval."""

import asyncio
from datetime import UTC
from uuid import uuid4

import pytest

from chunk_me.db.models import ArenaRun
from chunk_me.schemas.arena import ArenaStreamRequest, RetrievalSnapshot, SidePipelineConfig
from chunk_me.schemas.retrieval import RetrievalTelemetry, RetrieveResponse
from chunk_me.services.arena import ArenaService
from chunk_me.services.evaluator import ArenaEvaluator
from tests.unit.arena_fixtures import (
    FakeRetrievalService,
    FakeStreamingProvider,
    SpyObservability,
    make_recording_session_factory,
    parse_sse_frames,
    sample_chunk,
)
from tests.unit.evaluator_fixtures import StubJudgeProvider, judge_payload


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
    retrieval = FakeRetrievalService(
        default_response=RetrieveResponse(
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
    )
    provider = FakeStreamingProvider(
        default_script=["Grounded answer [1]."], input_tokens=40, output_tokens=10
    )
    obs = SpyObservability()
    service = ArenaService(
        session_factory=make_recording_session_factory(saved_runs),
        retrieval_service=retrieval,  # type: ignore[arg-type]
        providers={"gemini": provider, "openrouter": provider},
        observability=obs,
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
    assert ret_payload["near_miss_chunks"][0]["content"] == "Near-miss runner-up chunk."

    # Near-miss chunks must never leak into the LLM prompt.
    assert all("Near-miss runner-up chunk." not in p for p in provider.prompts)
    assert len(saved_runs[0].retrieval_a["near_miss_chunks"]) == 1

    trace = obs.traces[0]
    assert trace.input_data["query"] == "Explain near miss"
    assert trace.input_data["document_id"] == str(doc_id)
    assert trace.input_data["index_b_id"] is None
    assert "raw_text" not in trace.input_data
    assert trace.input_data["config_a"]["top_k"] == 5

    ret_span = next(s for s in trace.spans if s.name == "retrieval_shared")
    assert ret_span.output["chunk_count"] == 1
    assert ret_span.output["near_miss_count"] == 1
    assert ret_span.output["chunks"][0]["content"] == "Top evidence chunk."
    assert ret_span.output["near_miss_chunks"][0]["content"] == "Near-miss runner-up chunk."

    gen_a = next(g for g in trace.generations if g.name == "generation_a")
    assert gen_a.input_data["chunk_count"] == 1
    assert gen_a.input_data["chunk_ids"] == [str(top_chunk.chunk_id)]
    assert gen_a.input_data["strict_citations"] is True
    assert "chunks" not in gen_a.input_data

    assert trace.output["response_a"] == "Grounded answer [1]."
    assert trace.output["metrics_a"]["model"] == "gemini-3.5-flash-lite"
    assert trace.output["metrics_b"]["model"] == "openai/gpt-4.1-mini"


async def test_arena_langfuse_generation_ttft_judge_generation_and_dual_retrieval_spans() -> None:
    """Verify completion_start_time, llm_judge as GENERATION, and dual retrieval spans."""
    doc_id = uuid4()
    idx_a = uuid4()
    chunk_a = sample_chunk(0, "Side A dense-only evidence.")
    miss_a = sample_chunk(1, "Side A near-miss.").model_copy(
        update={"raw_rank": 2, "final_rank": 2}
    )
    chunk_b = sample_chunk(2, "Side B hybrid+rerank evidence.")
    miss_b = sample_chunk(3, "Side B near-miss.").model_copy(
        update={"raw_rank": 2, "final_rank": 2}
    )

    def _mode_response(
        *, retrieval_mode: str, use_reranker: bool, **_extra: object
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

    obs = SpyObservability()
    judge = StubJudgeProvider(
        payload_by_side={
            "a": judge_payload(faithfulness=0.85, answer_relevancy=0.82),
            "b": judge_payload(faithfulness=0.96, answer_relevancy=0.95),
        },
        input_tokens=210,
        output_tokens=45,
    )
    service = ArenaService(
        session_factory=make_recording_session_factory([]),
        retrieval_service=FakeRetrievalService(response_factory=_mode_response),  # type: ignore[arg-type]
        providers={
            "gemini": FakeStreamingProvider(
                default_script=["Answer [1]."], input_tokens=50, output_tokens=12
            )
        },
        evaluator=ArenaEvaluator(llm_provider=judge),
        observability=obs,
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

    trace = obs.traces[0]
    spans = {s.name: s for s in trace.spans}
    gens = {g.name: g for g in trace.generations}
    assert "retrieval_shared" not in spans
    assert spans["retrieval_a"].ended and spans["retrieval_b"].ended
    assert spans["retrieval_a"].input_data["retrieval_mode"] == "dense_only"
    assert spans["retrieval_b"].input_data["use_reranker"] is True
    assert spans["retrieval_a"].output["chunks"][0]["content"] == "Side A dense-only evidence."
    assert spans["retrieval_b"].output["near_miss_chunks"][0]["content"] == "Side B near-miss."
    assert spans["retrieval_a"].metadata["reranker_enabled"] is False
    assert spans["retrieval_b"].metadata["reranker_enabled"] is True

    for side in ("generation_a", "generation_b"):
        gen = gens[side]
        assert gen.obs_type == "generation" and gen.ended
        assert gen.completion_start_time is not None and gen.completion_start_time.tzinfo == UTC
        assert gen.usage_details == {"input": 50, "output": 12, "total": 62}

    judge_gen = gens["llm_judge"]
    assert judge_gen.obs_type == "generation" and judge_gen.ended
    assert judge_gen.model == "gemini-3.5-flash-lite"
    assert judge_gen.input_data["chunk_ids_a"] == [str(chunk_a.chunk_id)]
    assert judge_gen.input_data["chunk_ids_b"] == [str(chunk_b.chunk_id)]
    assert judge_gen.usage_details == {"input": 420, "output": 90, "total": 510}
    assert judge_gen.cost_details is not None and judge_gen.cost_details["total"] > 0.0


async def test_arena_retrieval_cancelled_error_ends_trace_and_disabled_spy_is_noop() -> None:
    """CancelledError during retrieval ends the active trace once; disabled spy records none."""
    doc_id = uuid4()
    idx_a = uuid4()

    class _CancellingRetrieval:
        async def retrieve(self, *_args: object, **_kwargs: object) -> RetrieveResponse:
            raise asyncio.CancelledError

    obs = SpyObservability(enabled=True)
    service = ArenaService(
        session_factory=make_recording_session_factory([]),
        retrieval_service=_CancellingRetrieval(),  # type: ignore[arg-type]
        providers={"gemini": FakeStreamingProvider(default_script=["unused"])},
        observability=obs,
    )
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="Cancel during retrieval",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash",
    )

    stream = service.stream_run(req, session_id="sess-cancel")
    with pytest.raises(asyncio.CancelledError):
        _ = [frame async for frame in stream]

    assert len(obs.traces) == 1
    assert obs.traces[0].ended is True

    disabled_spy = SpyObservability(enabled=False)
    handle = disabled_spy.start_trace(name="noop_test", session_id="sess-noop")
    assert handle.trace_id is None
    assert disabled_spy.traces == []
