"""Integration tests for HybridRetrievalService reranker fallbacks, routing, and telemetry."""

from typing import Any, cast
from uuid import uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.budget import DailyBudgetTracker
from chunk_me.core.model_catalog import calculate_cost_usd
from chunk_me.db.models import DocumentIndex
from chunk_me.services.llm.base import LLMProviderError
from chunk_me.services.reranker import (
    FlashRankReranker,
    ListwiseRerankResponse,
    LLMListwiseReranker,
    RerankCandidate,
    RerankerRegistry,
    RerankResult,
    RerankScore,
)
from chunk_me.services.retrieval import (
    FusedCandidate,
    HybridRetrievalService,
    ParentChunkData,
)
from tests.conftest import FakeRedis
from tests.unit.reranker_fixtures import (
    DummyEmbeddingProvider,
    FakeLLMProvider,
    RecordingTrace,
)


class _StubRetrievalService(HybridRetrievalService):
    def __init__(
        self,
        pool: list[FusedCandidate],
        *,
        parents: dict[Any, ParentChunkData] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._pool = pool
        self._parents = parents or {}

    async def _load_authorized_index(
        self,
        session: AsyncSession,
        *,
        document_id: Any,
        index_id: Any,
        session_id: str | None,
    ) -> DocumentIndex:
        _ = (session, session_id)
        return DocumentIndex(
            id=index_id,
            document_id=document_id,
            config_hash="c" * 64,
            strategy="parent_child" if self._parents else "recursive",
            config=(
                {
                    "strategy": "parent_child",
                    "parent_chunk_size": 1000,
                    "child_chunk_size": 250,
                    "child_overlap": 25,
                }
                if self._parents
                else {"strategy": "recursive", "chunk_size": 512, "chunk_overlap": 64}
            ),
            status="ready",
            total_chunks=len(self._pool),
            embedded_chunks=len(self._pool),
        )

    async def _execute_retrieval_query(
        self,
        session: AsyncSession,
        *,
        index_id: Any,
        query_text: str,
        query_vec: list[float] | None,
        candidate_k: int,
        rrf_k: int,
        **_kwargs: Any,
    ) -> list[FusedCandidate]:
        _ = (session, index_id, query_text, query_vec, rrf_k)
        return self._pool[:candidate_k]

    async def _fetch_parents(self, session: AsyncSession, parent_ids: set[Any]) -> dict[Any, Any]:
        _ = session
        return {pid: self._parents[pid] for pid in parent_ids if pid in self._parents}


async def test_retrieval_falls_back_to_rrf_on_llm_reranker_timeout_and_error(
    fake_redis: FakeRedis,
) -> None:
    c1 = FusedCandidate(
        chunk_id=uuid4(),
        parent_chunk_id=None,
        chunk_level="standard",
        chunk_index=0,
        content="RRF rank 1 table",
        token_count=5,
        page_number=1,
        section_path=None,
        dense_score=0.9,
        sparse_score=0.5,
        rrf_score=0.032,
    )
    c2 = FusedCandidate(
        chunk_id=uuid4(),
        parent_chunk_id=None,
        chunk_level="standard",
        chunk_index=1,
        content="RRF rank 2 prose",
        token_count=5,
        page_number=2,
        section_path=None,
        dense_score=0.8,
        sparse_score=0.4,
        rrf_score=0.025,
    )

    tracker_timeout = DailyBudgetTracker(cast(Redis, fake_redis), daily_cap_usd=1.0)
    trace_timeout = RecordingTrace()
    slow_llm = LLMListwiseReranker(
        providers={"gemini": FakeLLMProvider(ranked_ids=[str(c2.chunk_id)], delay_seconds=0.25)},
        budget_tracker=tracker_timeout,
        timeout_seconds=0.1,
    )
    slow_llm._timeout_seconds = 0.02
    registry_timeout = RerankerRegistry(llm_reranker=slow_llm)
    service_timeout = _StubRetrievalService(
        [c1, c2],
        embedding_provider=DummyEmbeddingProvider(),
        reranker_registry=registry_timeout,
    )
    res_timeout = await service_timeout.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="table values",
        top_k=2,
        use_reranker=True,
        reranker_model="llm_listwise",
        trace=trace_timeout,
        rerank_span_name="rerank_llm_timeout",
    )
    assert res_timeout.telemetry.reranker_enabled is False
    assert res_timeout.telemetry.rerank_timed_out is True
    assert res_timeout.telemetry.rerank_cost_usd == 0.0
    assert res_timeout.telemetry.rerank_input_tokens == 0
    assert res_timeout.telemetry.rerank_output_tokens == 0
    assert res_timeout.telemetry.reranker_model == "llm_listwise"
    assert [c.chunk_id for c in res_timeout.chunks] == [c1.chunk_id, c2.chunk_id]
    assert (await tracker_timeout.get_status()).spent_usd == 0.0
    assert len(trace_timeout.generations) == 1
    assert trace_timeout.generations[0].ended is True
    assert trace_timeout.generations[0].updates[-1]["output"] is None
    assert trace_timeout.generations[0].updates[-1]["level"] == "ERROR"

    tracker_err = DailyBudgetTracker(cast(Redis, fake_redis), daily_cap_usd=1.0)
    trace_err = RecordingTrace()
    error_llm = LLMListwiseReranker(
        providers={"gemini": FakeLLMProvider(error=LLMProviderError("provider 503"))},
        budget_tracker=tracker_err,
    )
    registry_err = RerankerRegistry(llm_reranker=error_llm)
    service_err = _StubRetrievalService(
        [c1, c2],
        embedding_provider=DummyEmbeddingProvider(),
        reranker_registry=registry_err,
    )
    res_err = await service_err.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="table values",
        top_k=2,
        use_reranker=True,
        reranker_model="llm_listwise",
        trace=trace_err,
    )
    assert res_err.telemetry.reranker_enabled is False
    assert res_err.telemetry.rerank_timed_out is False
    assert res_err.telemetry.rerank_cost_usd == 0.0
    assert res_err.telemetry.rerank_input_tokens == 0
    assert res_err.telemetry.rerank_output_tokens == 0
    assert res_err.telemetry.reranker_model == "llm_listwise"
    assert [c.chunk_id for c in res_err.chunks] == [c1.chunk_id, c2.chunk_id]
    assert (await tracker_err.get_status()).spent_usd == 0.0
    assert trace_err.generations[0].ended is True
    assert trace_err.generations[0].updates[-1]["level"] == "ERROR"

    _ = ListwiseRerankResponse(ranked_ids=[])


async def test_parent_child_llm_rerank_and_onnx_load_error_fallback() -> None:
    p1_id = uuid4()
    p2_id = uuid4()
    c1 = FusedCandidate(
        chunk_id=uuid4(),
        parent_chunk_id=p1_id,
        chunk_level="child",
        chunk_index=0,
        content="Child 1 prose",
        token_count=4,
        page_number=1,
        section_path="S1",
        dense_score=0.9,
        sparse_score=0.4,
        rrf_score=0.032,
    )
    c2 = FusedCandidate(
        chunk_id=uuid4(),
        parent_chunk_id=p2_id,
        chunk_level="child",
        chunk_index=1,
        content="Child 2 numeric table",
        token_count=4,
        page_number=2,
        section_path="S2",
        dense_score=0.8,
        sparse_score=0.4,
        rrf_score=0.025,
    )
    parents = {
        p1_id: ParentChunkData(
            id=p1_id,
            chunk_index=0,
            content="Parent 1 full prose",
            token_count=10,
            page_number=1,
            section_path="S1",
        ),
        p2_id: ParentChunkData(
            id=p2_id,
            chunk_index=1,
            content="Parent 2 full table",
            token_count=10,
            page_number=2,
            section_path="S2",
        ),
    }

    pc_trace = RecordingTrace()
    pc_llm = LLMListwiseReranker(
        providers={"gemini": FakeLLMProvider(ranked_ids=[str(c2.chunk_id), str(c1.chunk_id)])}
    )
    pc_service = _StubRetrievalService(
        [c1, c2],
        parents=parents,
        embedding_provider=DummyEmbeddingProvider(),
        reranker_registry=RerankerRegistry(llm_reranker=pc_llm),
    )
    res_pc = await pc_service.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="numeric table",
        top_k=2,
        use_reranker=True,
        hydrate_parents=True,
        rerank_target="child",
        reranker_model="llm_listwise",
        trace=pc_trace,
        rerank_span_name="rerank_child_llm",
    )
    assert res_pc.telemetry.reranker_enabled is True
    assert res_pc.telemetry.reranker_model == "llm_listwise"
    assert res_pc.telemetry.rerank_cost_usd > 0.0
    assert res_pc.telemetry.rerank_input_tokens == 120
    assert res_pc.telemetry.rerank_output_tokens == 24
    assert [c.chunk_id for c in res_pc.chunks] == [p2_id, p1_id]
    assert len(pc_trace.generations) == 1
    assert pc_trace.generations[0].name == "rerank_child_llm"

    class _BrokenRanker:
        def rerank(self, _request: Any) -> list[dict[str, Any]]:
            raise OSError("missing ONNX artifact")

    onnx_fail_registry = RerankerRegistry(
        factory=lambda name: FlashRankReranker(model_name=name, ranker=_BrokenRanker())
    )
    onnx_fail_service = _StubRetrievalService(
        [c1, c2],
        parents=parents,
        embedding_provider=DummyEmbeddingProvider(),
        reranker_registry=onnx_fail_registry,
    )
    res_onnx_fail = await onnx_fail_service.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="numeric table",
        top_k=2,
        use_reranker=True,
        hydrate_parents=True,
        rerank_target="child",
        reranker_model="ce-esci-MiniLM-L12-v2",
    )
    assert res_onnx_fail.telemetry.reranker_enabled is False
    assert res_onnx_fail.telemetry.rerank_timed_out is False
    assert res_onnx_fail.telemetry.rerank_cost_usd == 0.0
    assert res_onnx_fail.telemetry.reranker_model == "ce-esci-MiniLM-L12-v2"
    assert [c.chunk_id for c in res_onnx_fail.chunks] == [p1_id, p2_id]


async def test_llm_reranker_with_model_routes_provider_and_records_telemetry_and_trace() -> None:
    c1 = FusedCandidate(
        chunk_id=uuid4(),
        parent_chunk_id=None,
        chunk_level="standard",
        chunk_index=0,
        content="Prose passage",
        token_count=3,
        page_number=1,
        section_path="S1",
        dense_score=0.9,
        sparse_score=0.4,
        rrf_score=0.032,
    )
    c2 = FusedCandidate(
        chunk_id=uuid4(),
        parent_chunk_id=None,
        chunk_level="standard",
        chunk_index=1,
        content="Table | 2026 | 4.1%",
        token_count=5,
        page_number=2,
        section_path="S2",
        dense_score=0.8,
        sparse_score=0.4,
        rrf_score=0.025,
    )
    gemini_provider = FakeLLMProvider(ranked_ids=[str(c1.chunk_id), str(c2.chunk_id)])
    openrouter_provider = FakeLLMProvider(ranked_ids=[str(c2.chunk_id), str(c1.chunk_id)])
    base_llm = LLMListwiseReranker(
        providers={"gemini": gemini_provider, "openrouter": openrouter_provider},
        model_id="gemini-3.5-flash-lite",
    )
    registry = RerankerRegistry(llm_reranker=base_llm)
    trace = RecordingTrace()

    service = _StubRetrievalService(
        [c1, c2],
        embedding_provider=DummyEmbeddingProvider(),
        reranker_registry=registry,
    )
    res = await service.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="table 2026",
        top_k=2,
        use_reranker=True,
        reranker_model="llm_listwise",
        llm_reranker_model="qwen/qwen3.7-flash",
        trace=trace,
        rerank_span_name="rerank_llm_custom",
    )

    assert len(gemini_provider.calls) == 0
    assert len(openrouter_provider.calls) == 1
    assert openrouter_provider.calls[0]["model"] == "qwen/qwen3.7-flash"
    assert base_llm.llm_model_id == "gemini-3.5-flash-lite"
    assert [c.chunk_id for c in res.chunks] == [c2.chunk_id, c1.chunk_id]
    assert res.telemetry.reranker_model == "llm_listwise"
    assert res.telemetry.llm_reranker_model == "qwen/qwen3.7-flash"
    assert len(trace.generations) == 1
    assert trace.generations[0].model == "qwen/qwen3.7-flash"
    assert trace.generations[0].metadata["llm_model"] == "qwen/qwen3.7-flash"


async def test_llm_reranker_returns_result_with_openrouter_cost_and_telemetry() -> None:
    c1 = FusedCandidate(
        chunk_id=uuid4(),
        parent_chunk_id=None,
        chunk_level="standard",
        chunk_index=0,
        content="Prose passage",
        token_count=3,
        page_number=1,
        section_path="S1",
        dense_score=0.9,
        sparse_score=0.4,
        rrf_score=0.032,
    )
    c2 = FusedCandidate(
        chunk_id=uuid4(),
        parent_chunk_id=None,
        chunk_level="standard",
        chunk_index=1,
        content="Table | 2026 | 4.1%",
        token_count=5,
        page_number=2,
        section_path="S2",
        dense_score=0.8,
        sparse_score=0.4,
        rrf_score=0.025,
    )
    openrouter_provider = FakeLLMProvider(
        ranked_ids=[str(c2.chunk_id), str(c1.chunk_id)],
        input_tokens=2000,
        output_tokens=100,
    )
    reranker = LLMListwiseReranker(
        providers={"openrouter": openrouter_provider},
        model_id="openai/gpt-4.1-mini",
    )
    expected_cost = calculate_cost_usd(
        "openai/gpt-4.1-mini",
        input_tokens=2000,
        output_tokens=100,
    )

    traced_result = await reranker.rerank_traced(
        "table 2026",
        [
            RerankCandidate(id=str(c1.chunk_id), text=c1.content),
            RerankCandidate(id=str(c2.chunk_id), text=c2.content),
        ],
        top_k=2,
    )
    assert isinstance(traced_result, RerankResult)
    assert [s.id for s in traced_result.scores] == [str(c2.chunk_id), str(c1.chunk_id)]
    assert traced_result.input_tokens == 2000
    assert traced_result.output_tokens == 100
    assert traced_result.cost_usd == pytest.approx(expected_cost)

    plain_scores = await reranker.rerank(
        "table 2026",
        [RerankCandidate(id=str(c1.chunk_id), text=c1.content)],
        top_k=1,
    )
    assert isinstance(plain_scores, list)
    assert isinstance(plain_scores[0], RerankScore)

    class _FakeFlashRank:
        def rerank(self, request: Any) -> list[dict[str, Any]]:
            return [{"id": p["id"], "score": 0.9} for p in request.passages]

    registry = RerankerRegistry(
        llm_reranker=reranker,
        factory=lambda name: FlashRankReranker(model_name=name, ranker=_FakeFlashRank()),
    )
    service = _StubRetrievalService(
        [c1, c2],
        embedding_provider=DummyEmbeddingProvider(),
        reranker_registry=registry,
    )

    res_llm = await service.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="table 2026",
        top_k=2,
        use_reranker=True,
        reranker_model="llm_listwise",
        llm_reranker_model="openai/gpt-4.1-mini",
    )
    assert res_llm.telemetry.rerank_input_tokens == 2000
    assert res_llm.telemetry.rerank_output_tokens == 100
    assert res_llm.telemetry.rerank_cost_usd == pytest.approx(expected_cost)

    res_onnx = await service.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="table 2026",
        top_k=2,
        use_reranker=True,
        reranker_model="ms-marco-MiniLM-L-12-v2",
    )
    assert res_onnx.telemetry.rerank_input_tokens == 0
    assert res_onnx.telemetry.rerank_output_tokens == 0
    assert res_onnx.telemetry.rerank_cost_usd == 0.0
