"""Unit tests for per-side reranker_model ablation, retrieval API, and Langfuse metadata."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.api.v1.retrieval import get_retrieval_service
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.security import create_access_token
from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle
from chunk_me.schemas.arena import ArenaStreamRequest, SidePipelineConfig
from chunk_me.schemas.retrieval import RetrievalTelemetry, RetrievedChunk, RetrieveResponse
from chunk_me.services.arena import ArenaService
from chunk_me.services.llm.base import LLMStreamEvent


def _parse_sse_frames(raw_sse: str) -> list[tuple[str, dict[str, Any]]]:
    frames: list[tuple[str, dict[str, Any]]] = []
    for block in raw_sse.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_line = "{}"
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_line = line.split(":", 1)[1].strip()
        frames.append((event_name, json.loads(data_line)))
    return frames


class _SpySpan(SpanHandle):
    def __init__(self, name: str, input_data: Any, metadata: Any) -> None:
        super().__init__(None)
        self.name = name
        self.input_data = input_data
        self.metadata = metadata
        self.updates: list[dict[str, Any]] = []
        self.ended = False

    def update(self, **kwargs: Any) -> None:
        self.updates.append(kwargs)

    def end(self) -> None:
        self.ended = True


class _SpyTrace(TraceHandle):
    def __init__(self, name: str, metadata: dict[str, Any] | None, input_data: Any) -> None:
        super().__init__(None, None, trace_id="trace-rerank-ablation")
        self.name = name
        self.metadata = metadata or {}
        self.input_data = input_data
        self.spans: list[_SpySpan] = []
        self.updates: list[dict[str, Any]] = []

    def update(self, **kwargs: Any) -> None:
        self.updates.append(kwargs)

    def start_span(
        self,
        name: str,
        *,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> SpanHandle:
        span = _SpySpan(name, input_data, metadata)
        self.spans.append(span)
        return span


class _SpyObservability(ObservabilityClient):
    def __init__(self) -> None:
        super().__init__(None)
        self.traces: list[_SpyTrace] = []

    def start_trace(
        self,
        *,
        name: str,
        session_id: str | None = None,
        user_id: str | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        input_data: Any = None,
    ) -> TraceHandle:
        _ = (session_id, user_id, tags)
        trace = _SpyTrace(name, metadata, input_data)
        self.traces.append(trace)
        return trace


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

    try:
        SidePipelineConfig(llm_reranker_model="not-in-catalog/model")
    except ValidationError:
        pass
    else:
        raise AssertionError("Expected ValidationError for unsupported llm_reranker_model")


async def test_arena_ablation_divergent_reranker_runs_parallel_retrieval_and_logs_metadata() -> (
    None
):
    doc_id = uuid4()
    idx_id = uuid4()
    seen_rerankers: list[tuple[str | None, str | None]] = []

    class _FakeRetrievalService:
        def retrieval_defaults(self) -> Any:
            from chunk_me.services.retrieval import RetrievalDefaults

            return RetrievalDefaults(default_reranker_model="ms-marco-MiniLM-L-12-v2")

        def resolve_default_reranker_model(self) -> str:
            return "ms-marco-MiniLM-L-12-v2"

        async def ensure_index_ready(self, *_args: Any, **_kwargs: Any) -> object:
            return object()

        async def retrieve(
            self,
            _session: AsyncSession,
            *,
            document_id: UUID,
            index_id: UUID,
            query: str,
            reranker_model: str | None = None,
            rerank_span_name: str = "rerank_llm",
            **_kwargs: Any,
        ) -> RetrieveResponse:
            seen_rerankers.append((reranker_model, rerank_span_name))
            eff_model = reranker_model or "ms-marco-MiniLM-L-12-v2"
            cid = uuid4()
            return RetrieveResponse(
                document_id=document_id,
                index_id=index_id,
                query=query,
                chunks=[
                    RetrievedChunk(
                        chunk_id=cid,
                        source_chunk_id=cid,
                        chunk_level="standard",
                        chunk_index=0,
                        content=f"Evidence from {eff_model}",
                        token_count=6,
                        page_number=1,
                        dense_score=0.9,
                        sparse_score=0.5,
                        rrf_score=0.032,
                        rerank_score=0.95,
                        raw_rank=1,
                        final_rank=1,
                    )
                ],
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
                    reranker_max_length=1500 if eff_model == "llm_listwise" else 512,
                    strategy="recursive",
                ),
            )

    class _FakeProvider:
        async def stream(self, **_kwargs: Any) -> AsyncIterator[LLMStreamEvent]:
            yield LLMStreamEvent(delta="Answer [1].")
            yield LLMStreamEvent(
                is_final=True, input_tokens=20, output_tokens=5, finish_reason="stop"
            )

    class _FakeSession:
        def add(self, _obj: object) -> None:
            return None

        async def commit(self) -> None:
            return None

    @asynccontextmanager
    async def _session_factory() -> AsyncIterator[_FakeSession]:
        yield _FakeSession()

    obs = _SpyObservability()
    arena = ArenaService(
        session_factory=_session_factory,  # type: ignore[arg-type]
        retrieval_service=_FakeRetrievalService(),  # type: ignore[arg-type]
        providers={"gemini": _FakeProvider()},
        observability=obs,
    )

    request = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="Compare unemployment rate table",
        index_a_id=idx_id,
        model_a="gemini-3.5-flash-lite",
        run_eval=False,
        config_a=SidePipelineConfig(use_reranker=True, reranker_model=None),
        config_b=SidePipelineConfig(use_reranker=True, reranker_model="llm_listwise"),
    )

    raw_sse = "".join(
        [chunk async for chunk in arena.stream_run(request, session_id="sess-rerank-ablation")]
    )
    frames = _parse_sse_frames(raw_sse)

    retrieval_frames = [payload for event, payload in frames if event == "retrieval"]
    assert len(retrieval_frames) == 2
    assert {f["side"] for f in retrieval_frames} == {"a", "b"}
    assert retrieval_frames[0]["telemetry"]["reranker_model"] == "ms-marco-MiniLM-L-12-v2"
    assert retrieval_frames[1]["telemetry"]["reranker_model"] == "llm_listwise"
    assert (None, "rerank_llm_a") in seen_rerankers
    assert ("llm_listwise", "rerank_llm_b") in seen_rerankers

    assert len(obs.traces) == 1
    trace = obs.traces[0]
    assert trace.metadata["shared_retrieval"] is False
    assert trace.metadata["reranker_model_a"] == "ms-marco-MiniLM-L-12-v2"
    assert trace.metadata["reranker_model_b"] == "llm_listwise"
    assert "reranker(default_vs_llm_listwise)" in trace.name
    assert [s.name for s in trace.spans] == ["retrieval_a", "retrieval_b"]


async def test_retrieve_endpoint_validates_and_forwards_reranker_model(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    doc_id = uuid4()
    idx_id = uuid4()
    seen_models: list[str | None] = []

    class _StubRetrieval:
        async def retrieve(
            self,
            _session: AsyncSession,
            *,
            document_id: UUID,
            index_id: UUID,
            query: str,
            reranker_model: str | None = None,
            **_kwargs: Any,
        ) -> RetrieveResponse:
            seen_models.append(reranker_model)
            return RetrieveResponse(
                document_id=document_id,
                index_id=index_id,
                query=query,
                chunks=[],
                telemetry=RetrievalTelemetry(
                    embed_ms=1.0,
                    db_search_ms=1.0,
                    rerank_ms=2.0,
                    total_ms=4.0,
                    dense_candidates=0,
                    sparse_candidates=0,
                    fused_candidates=0,
                    hydrated_candidates=0,
                    reranker_enabled=False,
                    reranker_model=reranker_model,
                    strategy="recursive",
                ),
            )

    async def _dummy_db() -> AsyncIterator[AsyncSession]:
        yield None  # type: ignore[misc]

    token, _ = create_access_token(test_settings, role="demo", session_id="sess-ret")
    headers = {"Authorization": f"Bearer {token}"}

    test_app.dependency_overrides[get_db_session] = _dummy_db
    test_app.dependency_overrides[get_retrieval_service] = lambda: _StubRetrieval()
    try:
        bad_resp = await async_client.post(
            f"/api/v1/documents/{doc_id}/retrieve",
            headers=headers,
            json={
                "query": "test",
                "index_id": str(idx_id),
                "reranker_model": "rank_zephyr_7b_v1_full",
            },
        )
        assert bad_resp.status_code == 422

        for model_id in ("ce-esci-MiniLM-L12-v2", "llm_listwise"):
            ok_resp = await async_client.post(
                f"/api/v1/documents/{doc_id}/retrieve",
                headers=headers,
                json={
                    "query": "test",
                    "index_id": str(idx_id),
                    "reranker_model": model_id,
                },
            )
            assert ok_resp.status_code == 200
            assert ok_resp.json()["telemetry"]["reranker_model"] == model_id

        assert seen_models == ["ce-esci-MiniLM-L12-v2", "llm_listwise"]
    finally:
        test_app.dependency_overrides.clear()


async def test_arena_ablation_divergent_llm_reranker_models_runs_parallel_and_logs_metadata() -> (
    None
):
    doc_id = uuid4()
    idx_id = uuid4()
    seen_calls: list[tuple[str | None, str | None, str | None]] = []

    class _FakeRetrievalService:
        def retrieval_defaults(self) -> Any:
            from chunk_me.services.retrieval import RetrievalDefaults

            return RetrievalDefaults(
                default_reranker_model="ms-marco-MiniLM-L-12-v2",
                default_llm_reranker_model="gemini-3.5-flash-lite",
            )

        def resolve_default_reranker_model(self) -> str:
            return "ms-marco-MiniLM-L-12-v2"

        def resolve_default_llm_reranker_model(self) -> str:
            return "gemini-3.5-flash-lite"

        async def ensure_index_ready(self, *_args: Any, **_kwargs: Any) -> object:
            return object()

        async def retrieve(
            self,
            _session: AsyncSession,
            *,
            document_id: UUID,
            index_id: UUID,
            query: str,
            reranker_model: str | None = None,
            llm_reranker_model: str | None = None,
            rerank_span_name: str = "rerank_llm",
            **_kwargs: Any,
        ) -> RetrieveResponse:
            seen_calls.append((reranker_model, llm_reranker_model, rerank_span_name))
            eff_llm = llm_reranker_model or "gemini-3.5-flash-lite"
            cid = uuid4()
            return RetrieveResponse(
                document_id=document_id,
                index_id=index_id,
                query=query,
                chunks=[
                    RetrievedChunk(
                        chunk_id=cid,
                        source_chunk_id=cid,
                        chunk_level="standard",
                        chunk_index=0,
                        content=f"Evidence from {eff_llm}",
                        token_count=6,
                        page_number=1,
                        dense_score=0.9,
                        sparse_score=0.5,
                        rrf_score=0.032,
                        rerank_score=0.95,
                        raw_rank=1,
                        final_rank=1,
                    )
                ],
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
                    reranker_model="llm_listwise",
                    llm_reranker_model=eff_llm,
                    reranker_max_length=1500,
                    rerank_input_tokens=1200,
                    rerank_output_tokens=40,
                    rerank_cost_usd=0.0005 if eff_llm == "qwen/qwen3.7-flash" else 0.0002,
                    strategy="recursive",
                ),
            )

    class _FakeProvider:
        async def stream(self, **_kwargs: Any) -> AsyncIterator[LLMStreamEvent]:
            yield LLMStreamEvent(delta="Answer [1].")
            yield LLMStreamEvent(
                is_final=True, input_tokens=20, output_tokens=5, finish_reason="stop"
            )

    class _FakeSession:
        def add(self, _obj: object) -> None:
            return None

        async def commit(self) -> None:
            return None

    @asynccontextmanager
    async def _session_factory() -> AsyncIterator[_FakeSession]:
        yield _FakeSession()

    obs = _SpyObservability()
    arena = ArenaService(
        session_factory=_session_factory,  # type: ignore[arg-type]
        retrieval_service=_FakeRetrievalService(),  # type: ignore[arg-type]
        providers={"gemini": _FakeProvider()},
        observability=obs,
    )

    request = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="Compare LLM reranker models",
        index_a_id=idx_id,
        model_a="gemini-3.5-flash-lite",
        run_eval=False,
        config_a=SidePipelineConfig(use_reranker=True, reranker_model="llm_listwise"),
        config_b=SidePipelineConfig(
            use_reranker=True,
            reranker_model="llm_listwise",
            llm_reranker_model="qwen/qwen3.7-flash",
        ),
    )

    raw_sse = "".join(
        [chunk async for chunk in arena.stream_run(request, session_id="sess-llm-rerank")]
    )
    frames = _parse_sse_frames(raw_sse)

    retrieval_frames = [payload for event, payload in frames if event == "retrieval"]
    assert len(retrieval_frames) == 2
    by_side = {frame["side"]: frame["telemetry"] for frame in retrieval_frames}
    assert by_side["a"]["llm_reranker_model"] == "gemini-3.5-flash-lite"
    assert by_side["b"]["llm_reranker_model"] == "qwen/qwen3.7-flash"
    assert by_side["a"]["rerank_cost_usd"] == 0.0002
    assert by_side["b"]["rerank_cost_usd"] == 0.0005
    assert ("llm_listwise", None, "rerank_llm_a") in seen_calls
    assert ("llm_listwise", "qwen/qwen3.7-flash", "rerank_llm_b") in seen_calls

    assert len(obs.traces) == 1
    trace = obs.traces[0]
    assert trace.metadata["shared_retrieval"] is False
    assert trace.metadata["llm_reranker_model_a"] == "gemini-3.5-flash-lite"
    assert trace.metadata["llm_reranker_model_b"] == "qwen/qwen3.7-flash"
    assert trace.updates[-1]["output"]["rerank_cost_usd_a"] == 0.0002
    assert trace.updates[-1]["output"]["rerank_cost_usd_b"] == 0.0005
    assert "reranker_llm(default_vs_qwen3.7-flash)" in trace.name
    assert [s.name for s in trace.spans] == ["retrieval_a", "retrieval_b"]

    # Shared retrieval (model_comparison) records rerank_cost_usd_a once and rerank_cost_usd_b=0.0
    shared_request = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="Shared retrieval rerank cost",
        index_a_id=idx_id,
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash",
        run_eval=False,
        config_a=SidePipelineConfig(
            use_reranker=True,
            reranker_model="llm_listwise",
            llm_reranker_model="qwen/qwen3.7-flash",
        ),
    )
    shared_sse = "".join(
        [chunk async for chunk in arena.stream_run(shared_request, session_id="sess-llm-shared")]
    )
    shared_frames = _parse_sse_frames(shared_sse)
    shared_ret = [payload for event, payload in shared_frames if event == "retrieval"]
    assert len(shared_ret) == 1
    assert shared_ret[0]["side"] == "shared"
    assert shared_ret[0]["telemetry"]["rerank_cost_usd"] == 0.0005
    assert obs.traces[1].updates[-1]["output"]["rerank_cost_usd_a"] == 0.0005
    assert obs.traces[1].updates[-1]["output"]["rerank_cost_usd_b"] == 0.0


async def test_retrieve_endpoint_validates_and_forwards_llm_reranker_model(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    doc_id = uuid4()
    idx_id = uuid4()
    seen_calls: list[tuple[str | None, str | None]] = []

    class _StubRetrieval:
        async def retrieve(
            self,
            _session: AsyncSession,
            *,
            document_id: UUID,
            index_id: UUID,
            query: str,
            reranker_model: str | None = None,
            llm_reranker_model: str | None = None,
            **_kwargs: Any,
        ) -> RetrieveResponse:
            seen_calls.append((reranker_model, llm_reranker_model))
            return RetrieveResponse(
                document_id=document_id,
                index_id=index_id,
                query=query,
                chunks=[],
                telemetry=RetrievalTelemetry(
                    embed_ms=1.0,
                    db_search_ms=1.0,
                    rerank_ms=2.0,
                    total_ms=4.0,
                    dense_candidates=0,
                    sparse_candidates=0,
                    fused_candidates=0,
                    hydrated_candidates=0,
                    reranker_enabled=True,
                    reranker_model=reranker_model,
                    llm_reranker_model=llm_reranker_model,
                    strategy="recursive",
                ),
            )

    async def _dummy_db() -> AsyncIterator[AsyncSession]:
        yield None  # type: ignore[misc]

    token, _ = create_access_token(test_settings, role="demo", session_id="sess-ret-llm")
    headers = {"Authorization": f"Bearer {token}"}

    test_app.dependency_overrides[get_db_session] = _dummy_db
    test_app.dependency_overrides[get_retrieval_service] = lambda: _StubRetrieval()
    try:
        bad_resp = await async_client.post(
            f"/api/v1/documents/{doc_id}/retrieve",
            headers=headers,
            json={
                "query": "test",
                "index_id": str(idx_id),
                "reranker_model": "llm_listwise",
                "llm_reranker_model": "not-in-catalog/model",
            },
        )
        assert bad_resp.status_code == 422

        ok_resp = await async_client.post(
            f"/api/v1/documents/{doc_id}/retrieve",
            headers=headers,
            json={
                "query": "test",
                "index_id": str(idx_id),
                "reranker_model": "llm_listwise",
                "llm_reranker_model": "qwen/qwen3.7-flash",
            },
        )
        assert ok_resp.status_code == 200
        assert ok_resp.json()["telemetry"]["reranker_model"] == "llm_listwise"
        assert ok_resp.json()["telemetry"]["llm_reranker_model"] == "qwen/qwen3.7-flash"
        assert seen_calls == [("llm_listwise", "qwen/qwen3.7-flash")]
    finally:
        test_app.dependency_overrides.clear()
