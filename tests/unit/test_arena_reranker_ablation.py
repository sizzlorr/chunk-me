"""Unit tests for per-side reranker_model ablation and Langfuse metadata."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from chunk_me.schemas.arena import ArenaStreamRequest, SidePipelineConfig
from chunk_me.schemas.retrieval import RetrievalTelemetry, RetrieveResponse
from chunk_me.services.arena import ArenaService
from chunk_me.services.retrieval import RetrievalDefaults
from tests.unit.arena_fixtures import (
    FakeRetrievalService,
    FakeStreamingProvider,
    SpyObservability,
    make_recording_session_factory,
    parse_sse_frames,
    sample_chunk,
)


def test_side_pipeline_config_retrieval_key_diverges_on_reranker_model() -> None:
    cfg_default = SidePipelineConfig()
    cfg_esci = SidePipelineConfig(reranker_model="ce-esci-MiniLM-L12-v2")
    cfg_llm = SidePipelineConfig(reranker_model="llm_listwise")
    cfg_llm_qwen = SidePipelineConfig(
        reranker_model="llm_listwise",
        llm_reranker_model="qwen/qwen3.7-flash",
    )
    cfg_esci_stray_llm = SidePipelineConfig(
        reranker_model="ce-esci-MiniLM-L12-v2",
        llm_reranker_model="qwen/qwen3.7-flash",
    )

    assert cfg_default.retrieval_key() != cfg_esci.retrieval_key()
    assert cfg_esci.retrieval_key() != cfg_llm.retrieval_key()
    assert cfg_llm.retrieval_key() != cfg_llm_qwen.retrieval_key()
    assert cfg_esci.retrieval_key() == cfg_esci_stray_llm.retrieval_key()

    with pytest.raises(ValidationError):
        SidePipelineConfig(llm_reranker_model="not-in-catalog/model")


class _RerankAblationRetrieval(FakeRetrievalService):
    def retrieval_defaults(self) -> RetrievalDefaults:
        return RetrievalDefaults(
            default_reranker_model="ms-marco-MiniLM-L-12-v2",
            default_llm_reranker_model="gemini-3.5-flash-lite",
        )

    def resolve_default_reranker_model(self) -> str:
        return "ms-marco-MiniLM-L-12-v2"

    def resolve_default_llm_reranker_model(self) -> str:
        return "gemini-3.5-flash-lite"


@pytest.mark.parametrize(
    (
        "cfg_a",
        "cfg_b",
        "expected_models",
        "expected_trace_substr",
        "expected_costs",
        "check_shared_cost",
    ),
    [
        (
            SidePipelineConfig(use_reranker=True, reranker_model=None),
            SidePipelineConfig(use_reranker=True, reranker_model="llm_listwise"),
            ("ms-marco-MiniLM-L-12-v2", "llm_listwise"),
            "reranker(default_vs_llm_listwise)",
            (0.0, 0.0),
            False,
        ),
        (
            SidePipelineConfig(use_reranker=True, reranker_model="llm_listwise"),
            SidePipelineConfig(
                use_reranker=True,
                reranker_model="llm_listwise",
                llm_reranker_model="qwen/qwen3.7-flash",
            ),
            ("llm_listwise", "llm_listwise"),
            "reranker_llm(default_vs_qwen3.7-flash)",
            (0.0002, 0.0005),
            True,
        ),
    ],
)
async def test_arena_ablation_divergent_rerankers_run_parallel_and_log_metadata(
    cfg_a: SidePipelineConfig,
    cfg_b: SidePipelineConfig,
    expected_models: tuple[str, str],
    expected_trace_substr: str,
    expected_costs: tuple[float, float],
    check_shared_cost: bool,
) -> None:
    doc_id = uuid4()
    idx_id = uuid4()

    def _build_response(
        *,
        document_id: object,
        index_id: object,
        query: str,
        reranker_model: str | None = None,
        llm_reranker_model: str | None = None,
        **_extra: object,
    ) -> RetrieveResponse:
        eff_model = reranker_model or "ms-marco-MiniLM-L-12-v2"
        eff_llm = llm_reranker_model or "gemini-3.5-flash-lite"
        cost = (
            (0.0005 if eff_llm == "qwen/qwen3.7-flash" else 0.0002)
            if eff_model == "llm_listwise" and check_shared_cost
            else 0.0
        )
        return RetrieveResponse(
            document_id=document_id,  # type: ignore[arg-type]
            index_id=index_id,  # type: ignore[arg-type]
            query=query,
            chunks=[sample_chunk(0, f"Evidence from {eff_model}/{eff_llm}")],
            telemetry=RetrievalTelemetry(
                embed_ms=2.0,
                db_search_ms=4.0,
                rerank_ms=12.0,
                total_ms=18.0,
                dense_candidates=4,
                sparse_candidates=2,
                fused_candidates=5,
                hydrated_candidates=5,
                reranker_enabled=True,
                rerank_candidates=5,
                reranker_model=eff_model,
                llm_reranker_model=eff_llm if eff_model == "llm_listwise" else None,
                reranker_max_length=1500 if eff_model == "llm_listwise" else 512,
                rerank_cost_usd=cost,
                strategy="recursive",
            ),
        )

    retrieval = _RerankAblationRetrieval(response_factory=_build_response)
    obs = SpyObservability()
    arena = ArenaService(
        session_factory=make_recording_session_factory([]),
        retrieval_service=retrieval,  # type: ignore[arg-type]
        providers={"gemini": FakeStreamingProvider(default_script=["Answer [1]."])},
        observability=obs,
    )

    request = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="Compare rerankers",
        index_a_id=idx_id,
        model_a="gemini-3.5-flash-lite",
        run_eval=False,
        config_a=cfg_a,
        config_b=cfg_b,
    )
    frames = parse_sse_frames(
        "".join([chunk async for chunk in arena.stream_run(request, session_id="sess-rerank")])
    )
    by_side = {p["side"]: p["telemetry"] for e, p in frames if e == "retrieval"}
    assert set(by_side) == {"a", "b"}
    assert (by_side["a"]["reranker_model"], by_side["b"]["reranker_model"]) == expected_models
    assert (by_side["a"]["rerank_cost_usd"], by_side["b"]["rerank_cost_usd"]) == expected_costs
    assert {c.get("rerank_span_name") for c in retrieval.call_kwargs} == {
        "rerank_llm_a",
        "rerank_llm_b",
    }

    trace = obs.traces[0]
    assert trace.metadata["shared_retrieval"] is False
    assert trace.metadata["reranker_model_a"] == expected_models[0]
    assert trace.metadata["reranker_model_b"] == expected_models[1]
    assert expected_trace_substr in trace.name
    assert [s.name for s in trace.spans] == ["retrieval_a", "retrieval_b"]

    if check_shared_cost:
        assert trace.metadata["llm_reranker_model_a"] == "gemini-3.5-flash-lite"
        assert trace.metadata["llm_reranker_model_b"] == "qwen/qwen3.7-flash"
        assert trace.updates[-1]["output"]["rerank_cost_usd_a"] == expected_costs[0]
        assert trace.updates[-1]["output"]["rerank_cost_usd_b"] == expected_costs[1]

        shared_req = ArenaStreamRequest(
            document_id=doc_id,
            mode="model_comparison",
            query="Shared retrieval rerank cost",
            index_a_id=idx_id,
            model_a="gemini-3.5-flash-lite",
            model_b="gemini-3.5-flash",
            run_eval=False,
            config_a=cfg_b,
        )
        shared_frames = parse_sse_frames(
            "".join([c async for c in arena.stream_run(shared_req, session_id="sess-llm-shared")])
        )
        shared_ret = [p for e, p in shared_frames if e == "retrieval"]
        assert len(shared_ret) == 1 and shared_ret[0]["side"] == "shared"
        assert shared_ret[0]["telemetry"]["rerank_cost_usd"] == 0.0005
        assert obs.traces[1].updates[-1]["output"]["rerank_cost_usd_a"] == 0.0005
        assert obs.traces[1].updates[-1]["output"]["rerank_cost_usd_b"] == 0.0
