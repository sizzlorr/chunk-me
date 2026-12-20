"""Unit tests for OpenRouterProvider, ArenaService, schemas, and Arena HTTP routes."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.api.v1.arena import get_arena_service
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.security import create_access_token
from chunk_me.db.models import ArenaRun
from chunk_me.schemas.arena import (
    ArenaBenchmarksResponse,
    ArenaModeCounts,
    ArenaRetrySideRequest,
    ArenaRunRead,
    ArenaStreamRequest,
    BenchmarkBucket,
    RetrievalSnapshot,
    SidePipelineConfig,
)
from chunk_me.schemas.retrieval import (
    RetrievalTelemetry,
    RetrievedChunk,
    RetrieveRequest,
    RetrieveResponse,
)
from chunk_me.services.arena import (
    ArenaRunNotFoundError,
    ArenaService,
    build_grounded_rag_prompt,
    order_chunks_for_context,
)
from chunk_me.services.llm.base import LLMStreamEvent, MissingLLMApiKeyError
from chunk_me.services.llm.openrouter import OpenRouterProvider
from chunk_me.services.retrieval import IndexNotFoundError, IndexNotReadyError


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


def _sample_chunk(chunk_index: int = 0, text: str = "Hybrid RRF chunk.") -> RetrievedChunk:
    cid = uuid4()
    return RetrievedChunk(
        chunk_id=cid,
        source_chunk_id=cid,
        chunk_level="standard",
        chunk_index=chunk_index,
        content=text,
        token_count=6,
        page_number=1,
        section_path="Overview",
        dense_score=0.91,
        sparse_score=0.45,
        rrf_score=0.032,
        rerank_score=0.96,
        raw_rank=1,
        final_rank=1,
    )


def _sample_retrieval_response(doc_id: UUID, index_id: UUID, strategy: str) -> RetrieveResponse:
    return RetrieveResponse(
        document_id=doc_id,
        index_id=index_id,
        query="What is RRF?",
        chunks=[_sample_chunk(0, f"Evidence from {strategy} index.")],
        telemetry=RetrievalTelemetry(
            embed_ms=5.0,
            db_search_ms=8.0,
            rerank_ms=10.0,
            total_ms=23.0,
            dense_candidates=5,
            sparse_candidates=3,
            fused_candidates=6,
            hydrated_candidates=6,
            reranker_enabled=True,
            strategy=strategy,
        ),
    )


def test_arena_stream_request_validation_and_grounded_prompt() -> None:
    """ArenaStreamRequest enforces mode invariants and prompt formats numbered citations."""
    doc_id = uuid4()
    idx_a = uuid4()
    idx_b = uuid4()

    req_model = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="  Explain RRF  ",
        index_a_id=idx_a,
        index_b_id=idx_b,
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
    )
    assert req_model.query == "Explain RRF"
    assert req_model.index_b_id is None

    req_strat = ArenaStreamRequest(
        document_id=doc_id,
        mode="strategy_comparison",
        query="Explain RRF",
        index_a_id=idx_a,
        index_b_id=idx_b,
        model_a="gemini-3.5-flash-lite",
        judge_model="openai/gpt-4.1-mini",
    )
    assert req_strat.model_b == "gemini-3.5-flash-lite"
    assert req_strat.judge_model == "openai/gpt-4.1-mini"

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="model_comparison",
            query="Explain RRF",
            index_a_id=idx_a,
            model_a="gemini-3.5-flash-lite",
            model_b="openai/gpt-4.1-mini",
            judge_model="unknown/not-allowlisted",
        )

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="strategy_comparison",
            query="Explain RRF",
            index_a_id=idx_a,
            index_b_id=idx_a,
            model_a="gemini-3.5-flash-lite",
        )

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="model_comparison",
            query="Explain RRF",
            index_a_id=idx_a,
            model_a="unknown/model",
            model_b="gemini-3.5-flash-lite",
        )

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="model_comparison",
            query="Explain RRF",
            index_a_id=idx_a,
            model_a="gemini-3.5-flash-lite",
            model_b="openai/gpt-4.1-mini",
            config_a=SidePipelineConfig(use_reranker=True),
            config_b=SidePipelineConfig(use_reranker=False),
        )

    identical_custom = SidePipelineConfig(use_reranker=False, top_k=8)
    req_model_custom = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="Explain RRF",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
        config_a=identical_custom,
        config_b=identical_custom,
    )
    assert req_model_custom.resolved_configs() == (identical_custom, identical_custom)

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="strategy_comparison",
            query="Explain RRF",
            index_a_id=idx_a,
            index_b_id=idx_b,
            model_a="gemini-3.5-flash-lite",
            model_b="openai/gpt-4.1-mini",
        )

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="strategy_comparison",
            query="Explain RRF",
            index_a_id=idx_a,
            index_b_id=idx_b,
            model_a="gemini-3.5-flash-lite",
            config_a=SidePipelineConfig(top_k=5),
            config_b=SidePipelineConfig(top_k=8),
        )

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="ablation",
            query="Explain RRF",
            index_a_id=idx_a,
            index_b_id=idx_b,
            model_a="gemini-3.5-flash-lite",
        )

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="ablation",
            query="Explain RRF",
            index_a_id=idx_a,
            index_b_id=idx_a,
            model_a="gemini-3.5-flash-lite",
            model_b="openai/gpt-4.1-mini",
        )

    sys_p, user_p = build_grounded_rag_prompt("Explain RRF", [_sample_chunk(0, "Chunk body")])
    assert "[1]" in sys_p
    assert "[1] (Page 1 | Section Overview)\nChunk body" in user_p


async def test_openrouter_provider_streams_deltas_and_final_usage_chunk() -> None:
    """OpenRouterProvider yields text deltas and extracts final usage when choices=[]."""
    no_key = OpenRouterProvider(Settings(app_env="test", openrouter_api_key=None))
    with pytest.raises(MissingLLMApiKeyError):
        async for _ in no_key.stream(
            prompt="hi",
            system_prompt="sys",
            model="openai/gpt-4.1-mini",
        ):
            pass

    async def _fake_stream() -> AsyncIterator[Any]:
        yield SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="Hello "), finish_reason=None)],
            usage=None,
        )
        yield SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="[1]."), finish_reason="stop")],
            usage=None,
        )
        yield SimpleNamespace(
            choices=[],
            usage=SimpleNamespace(prompt_tokens=42, completion_tokens=11),
        )

    class _FakeCompletions:
        async def create(self, **_kwargs: Any) -> AsyncIterator[Any]:
            return _fake_stream()

    fake_openai = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    provider = OpenRouterProvider(
        Settings(app_env="test", openrouter_api_key=SecretStr("sk-or-test")),
        openai_client=fake_openai,  # type: ignore[arg-type]
    )

    events = [
        ev
        async for ev in provider.stream(
            prompt="Explain",
            system_prompt="Cite",
            model="openai/gpt-4.1-mini",
        )
    ]
    assert [e.delta for e in events if e.delta] == ["Hello ", "[1]."]
    final = events[-1]
    assert final.is_final is True
    assert final.input_tokens == 42
    assert final.output_tokens == 11
    assert final.finish_reason == "stop"


class _FakeRetrievalService:
    def __init__(self, responses_by_index: dict[UUID, RetrieveResponse]) -> None:
        self._responses_by_index = responses_by_index
        self.calls: list[UUID] = []

    async def ensure_index_ready(
        self,
        _session: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        session_id: str | None,
    ) -> None:
        _ = (document_id, session_id)
        if index_id not in self._responses_by_index:
            raise IndexNotFoundError("Missing index")

    async def retrieve(
        self,
        _session: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        query: str,
        top_k: int = 5,
        use_reranker: bool = True,
        rrf_k: int = 60,
        session_id: str | None = None,
        **_extra: object,
    ) -> RetrieveResponse:
        _ = (document_id, query, top_k, use_reranker, rrf_k, session_id)
        self.calls.append(index_id)
        await asyncio.sleep(0.005)
        return self._responses_by_index[index_id]


class _FakeStreamingProvider:
    def __init__(self, script_by_model: dict[str, list[str | Exception]]) -> None:
        self._script_by_model = script_by_model

    async def stream(
        self,
        *,
        prompt: str,
        system_prompt: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> AsyncIterator[LLMStreamEvent]:
        _ = (prompt, system_prompt, temperature, max_tokens)
        steps = self._script_by_model[model]
        for item in steps:
            await asyncio.sleep(0.005)
            if isinstance(item, Exception):
                raise item
            yield LLMStreamEvent(delta=item)
        yield LLMStreamEvent(
            is_final=True, input_tokens=100, output_tokens=20, finish_reason="stop"
        )


class _RecordingSession:
    def __init__(self, saved_runs: list[ArenaRun]) -> None:
        self._saved_runs = saved_runs

    def add(self, obj: Any) -> None:
        if isinstance(obj, ArenaRun):
            self._saved_runs.append(obj)

    async def commit(self) -> None:
        return None


def _make_recording_session_factory(saved_runs: list[ArenaRun]) -> Any:
    @asynccontextmanager
    async def _ctx() -> AsyncIterator[Any]:
        yield _RecordingSession(saved_runs)

    return _ctx


async def test_arena_service_model_comparison_streams_and_persists() -> None:
    """model_comparison runs 1 shared retrieval, interleaves deltas, and persists ArenaRun."""
    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []

    retrieval = _FakeRetrievalService(
        {idx_a: _sample_retrieval_response(doc_id, idx_a, "markdown")}
    )
    gemini_stub = _FakeStreamingProvider({"gemini-3.5-flash-lite": ["Gem ", "answer [1]."]})
    openrouter_stub = _FakeStreamingProvider({"openai/gpt-4.1-mini": ["GPT ", "reply [1]."]})

    service = ArenaService(
        session_factory=_make_recording_session_factory(saved_runs),
        retrieval_service=retrieval,  # type: ignore[arg-type]
        providers={"gemini": gemini_stub, "openrouter": openrouter_stub},
    )
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="What is RRF?",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
    )

    raw_frames = [frame async for frame in service.stream_run(req, session_id="sess-1")]
    parsed = _parse_sse_frames("".join(raw_frames))
    event_names = [name for name, _ in parsed]

    assert retrieval.calls == [idx_a]
    assert event_names[0] == "run_started"
    assert event_names[1] == "retrieval"
    assert parsed[1][1]["side"] == "shared"
    assert "streams_done" in event_names
    assert event_names[-1] == "done"

    deltas_a = [p["text"] for n, p in parsed if n == "delta" and p["side"] == "a"]
    deltas_b = [p["text"] for n, p in parsed if n == "delta" and p["side"] == "b"]
    assert "".join(deltas_a) == "Gem answer [1]."
    assert "".join(deltas_b) == "GPT reply [1]."

    metrics_by_side = {p["side"]: p for n, p in parsed if n == "metrics"}
    assert metrics_by_side["a"]["ttft_ms"] > 0
    assert metrics_by_side["a"]["input_tokens"] == 100
    assert metrics_by_side["b"]["cost_usd"] > 0

    assert len(saved_runs) == 1
    assert saved_runs[0].mode == "model_comparison"
    assert saved_runs[0].response_a == "Gem answer [1]."
    assert saved_runs[0].response_b == "GPT reply [1]."


async def test_arena_service_strategy_comparison_and_error_isolation() -> None:
    """strategy_comparison runs 2 parallel retrievals and isolates Side A stream failure."""
    doc_id = uuid4()
    idx_a = uuid4()
    idx_b = uuid4()
    saved_runs: list[ArenaRun] = []

    retrieval = _FakeRetrievalService(
        {
            idx_a: _sample_retrieval_response(doc_id, idx_a, "markdown"),
            idx_b: _sample_retrieval_response(doc_id, idx_b, "recursive"),
        }
    )

    class _SideAwareProvider:
        async def stream(
            self,
            *,
            prompt: str,
            system_prompt: str,
            model: str,
            temperature: float = 0.2,
            max_tokens: int = 1024,
        ) -> AsyncIterator[LLMStreamEvent]:
            _ = (system_prompt, model, temperature, max_tokens)
            if "markdown index" in prompt:
                yield LLMStreamEvent(delta="Partial ")
                raise RuntimeError("Upstream 502 on Side A")
            await asyncio.sleep(0.01)
            yield LLMStreamEvent(delta="Complete answer [1].")
            yield LLMStreamEvent(is_final=True, input_tokens=80, output_tokens=15)

    service = ArenaService(
        session_factory=_make_recording_session_factory(saved_runs),
        retrieval_service=retrieval,  # type: ignore[arg-type]
        providers={"gemini": _SideAwareProvider()},
    )
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="strategy_comparison",
        query="Compare strategies",
        index_a_id=idx_a,
        index_b_id=idx_b,
        model_a="gemini-3.5-flash-lite",
    )

    raw_frames = [frame async for frame in service.stream_run(req, session_id="sess-2")]
    parsed = _parse_sse_frames("".join(raw_frames))

    retrieval_sides = [p["side"] for n, p in parsed if n == "retrieval"]
    assert retrieval_sides == ["a", "b"]
    errors = [(p["side"], p["message"]) for n, p in parsed if n == "error"]
    assert errors == [("a", "Upstream 502 on Side A")]

    metrics_by_side = {p["side"]: p for n, p in parsed if n == "metrics"}
    assert metrics_by_side["a"]["error"] == "Upstream 502 on Side A"
    assert metrics_by_side["b"]["error"] is None
    assert len(saved_runs) == 1
    assert saved_runs[0].index_b_id == idx_b
    assert saved_runs[0].retrieval_b is not None
    assert saved_runs[0].response_b == "Complete answer [1]."


async def test_arena_http_endpoints_auth_validation_and_sse(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """HTTP routes enforce auth, validate indexes before streaming, and emit SSE frames."""
    token, _ = create_access_token(test_settings, role="demo", session_id="sess-http")
    headers = {"Authorization": f"Bearer {token}"}
    doc_id = uuid4()
    idx_a = uuid4()

    unauth = await async_client.get("/api/v1/models")
    assert unauth.status_code == 401

    models_resp = await async_client.get("/api/v1/models", headers=headers)
    assert models_resp.status_code == 200
    models_body = models_resp.json()
    assert len(models_body) >= 5
    assert all(m["available"] is False for m in models_body)

    class _FakeDb:
        async def scalars(self, _stmt: Any) -> list[ArenaRun]:
            return [
                ArenaRun(
                    id=uuid4(),
                    session_id="sess-http",
                    document_id=doc_id,
                    mode="model_comparison",
                    query="Test query",
                    index_a_id=idx_a,
                    index_b_id=None,
                    model_a="gemini-3.5-flash-lite",
                    model_b="openai/gpt-4.1-mini",
                    retrieval_a={
                        "chunks": [],
                        "telemetry": {
                            "embed_ms": 1.0,
                            "db_search_ms": 2.0,
                            "rerank_ms": 0.0,
                            "total_ms": 3.0,
                            "dense_candidates": 0,
                            "sparse_candidates": 0,
                            "fused_candidates": 0,
                            "hydrated_candidates": 0,
                            "reranker_enabled": False,
                            "strategy": "recursive",
                        },
                    },
                    retrieval_b=None,
                    response_a="Answer A",
                    response_b="Answer B",
                    metrics_a={
                        "side": "a",
                        "model": "gemini-3.5-flash-lite",
                        "ttft_ms": 50.0,
                        "total_ms": 100.0,
                        "input_tokens": 10,
                        "output_tokens": 5,
                        "cost_usd": 0.0001,
                    },
                    metrics_b={
                        "side": "b",
                        "model": "openai/gpt-4.1-mini",
                        "ttft_ms": 60.0,
                        "total_ms": 120.0,
                        "input_tokens": 10,
                        "output_tokens": 5,
                        "cost_usd": 0.0001,
                    },
                    eval_result=None,
                    langfuse_trace_id="trace-http-123",
                    created_at=datetime.now(tz=UTC),
                )
            ]

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield _FakeDb()  # type: ignore[misc]

    class _StubArenaService:
        def __init__(self, *, validate_error: Exception | None = None) -> None:
            self._validate_error = validate_error

        async def validate_indexes(
            self,
            _db: AsyncSession,
            *,
            request: ArenaStreamRequest,
            session_id: str,
        ) -> None:
            _ = (request, session_id)
            if self._validate_error is not None:
                raise self._validate_error

        async def stream_run(
            self,
            _request: ArenaStreamRequest,
            *,
            session_id: str,
        ) -> AsyncIterator[str]:
            _ = session_id
            yield 'event: run_started\ndata: {"run_id":"1"}\n\n'
            yield 'event: done\ndata: {"run_id":"1"}\n\n'

    test_app.state.settings = test_settings.model_copy(
        update={"langfuse_project_id": "proj-http-1"}
    )
    test_app.dependency_overrides[get_db_session] = _override_db
    try:
        runs_resp = await async_client.get(
            f"/api/v1/arena/runs?document_id={doc_id}",
            headers=headers,
        )
        assert runs_resp.status_code == 200
        runs_body = runs_resp.json()
        assert len(runs_body) == 1
        assert runs_body[0]["langfuse_trace_id"] == "trace-http-123"
        assert (
            runs_body[0]["langfuse_trace_url"]
            == "https://cloud.langfuse.com/project/proj-http-1/traces/trace-http-123"
        )

        req_payload = {
            "document_id": str(doc_id),
            "mode": "model_comparison",
            "query": "Test query",
            "index_a_id": str(idx_a),
            "model_a": "gemini-3.5-flash-lite",
            "model_b": "openai/gpt-4.1-mini",
        }

        test_app.dependency_overrides[get_arena_service] = lambda: _StubArenaService(
            validate_error=IndexNotFoundError("not found")
        )
        r404 = await async_client.post("/api/v1/arena/stream", headers=headers, json=req_payload)
        assert r404.status_code == 404

        test_app.dependency_overrides[get_arena_service] = lambda: _StubArenaService(
            validate_error=IndexNotReadyError("not ready")
        )
        r409 = await async_client.post("/api/v1/arena/stream", headers=headers, json=req_payload)
        assert r409.status_code == 409

        test_app.dependency_overrides[get_arena_service] = lambda: _StubArenaService()
        r200 = await async_client.post("/api/v1/arena/stream", headers=headers, json=req_payload)
        assert r200.status_code == 200
        assert r200.headers["content-type"].startswith("text/event-stream")
        frames = _parse_sse_frames(r200.text)
        assert [name for name, _ in frames] == ["run_started", "done"]
    finally:
        test_app.dependency_overrides.clear()


async def test_arena_retry_side_service_and_http_endpoint(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """Retry-side reuses stored retrieval context, updates only target side, and streams SSE."""
    doc_id = uuid4()
    idx_a = uuid4()
    run_id = uuid4()

    stored_run = ArenaRun(
        id=run_id,
        session_id="sess-retry",
        document_id=doc_id,
        mode="model_comparison",
        query="What is RRF?",
        index_a_id=idx_a,
        index_b_id=None,
        model_a="gemini-3.5-flash-lite",
        model_b="deepseek/deepseek-v4.1-flash",
        retrieval_a=_sample_retrieval_response(doc_id, idx_a, "markdown").model_dump(
            mode="json", exclude={"document_id", "index_id", "query"}
        ),
        retrieval_b=None,
        response_a="Healthy side A answer [1].",
        response_b="",
        metrics_a={
            "side": "a",
            "model": "gemini-3.5-flash-lite",
            "ttft_ms": 40.0,
            "total_ms": 120.0,
            "input_tokens": 50,
            "output_tokens": 12,
            "cost_usd": 0.00001,
            "error": None,
        },
        metrics_b={
            "side": "b",
            "model": "deepseek/deepseek-v4.1-flash",
            "ttft_ms": None,
            "total_ms": 50.0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
            "error": "Error code: 403",
        },
        eval_result=None,
        created_at=datetime.now(tz=UTC),
    )

    class _RunSession:
        async def scalar(self, _stmt: Any) -> ArenaRun | None:
            return stored_run

        async def commit(self) -> None:
            return None

    def _make_run_session_factory() -> Any:
        @asynccontextmanager
        async def _ctx() -> AsyncIterator[Any]:
            yield _RunSession()

        return _ctx

    openrouter_stub = _FakeStreamingProvider(
        {"deepseek/deepseek-v4.1-flash": ["Recovered ", "Side B [1]."]}
    )
    service = ArenaService(
        session_factory=_make_run_session_factory(),
        retrieval_service=_FakeRetrievalService({}),  # type: ignore[arg-type]
        providers={"openrouter": openrouter_stub},
    )

    raw_frames = [
        frame
        async for frame in service.stream_retry_side(
            run_id=run_id,
            request=ArenaRetrySideRequest(side="b"),
            session_id="sess-retry",
        )
    ]
    parsed = _parse_sse_frames("".join(raw_frames))
    assert [n for n, _ in parsed] == ["delta", "delta", "metrics", "done"]
    assert stored_run.response_a == "Healthy side A answer [1]."
    assert stored_run.response_b == "Recovered Side B [1]."
    assert stored_run.metrics_b["error"] is None
    assert stored_run.metrics_b["output_tokens"] == 20

    # HTTP endpoint checks
    token, _ = create_access_token(test_settings, role="demo", session_id="sess-retry")
    headers = {"Authorization": f"Bearer {token}"}

    unauth = await async_client.post(f"/api/v1/arena/runs/{run_id}/retry-side", json={"side": "b"})
    assert unauth.status_code == 401

    class _StubRetryArenaService:
        def __init__(self, *, missing: bool = False) -> None:
            self._missing = missing

        async def load_accessible_run(
            self,
            _db: AsyncSession,
            *,
            run_id: UUID,
            session_id: str,
        ) -> ArenaRun:
            _ = (run_id, session_id)
            if self._missing:
                raise ArenaRunNotFoundError("not found")
            return stored_run

        async def stream_retry_side(
            self,
            *,
            run_id: UUID,
            request: ArenaRetrySideRequest,
            session_id: str,
        ) -> AsyncIterator[str]:
            _ = (request, session_id)
            yield 'event: delta\ndata: {"side":"b","text":"ok"}\n\n'
            yield f'event: done\ndata: {{"run_id":"{run_id}","side":"b"}}\n\n'

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield _RunSession()  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    try:
        test_app.dependency_overrides[get_arena_service] = lambda: _StubRetryArenaService(
            missing=True
        )
        r404 = await async_client.post(
            f"/api/v1/arena/runs/{run_id}/retry-side",
            headers=headers,
            json={"side": "b"},
        )
        assert r404.status_code == 404

        test_app.dependency_overrides[get_arena_service] = lambda: _StubRetryArenaService()
        r200 = await async_client.post(
            f"/api/v1/arena/runs/{run_id}/retry-side",
            headers=headers,
            json={"side": "b"},
        )
        assert r200.status_code == 200
        assert r200.headers["content-type"].startswith("text/event-stream")
        http_frames = _parse_sse_frames(r200.text)
        assert [name for name, _ in http_frames] == ["delta", "done"]
    finally:
        test_app.dependency_overrides.clear()


async def test_clear_arena_runs_enforces_auth_and_session_scope(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """DELETE /api/v1/arena/runs deletes session runs for accessible docs and guards 401/404."""
    doc_id = uuid4()
    token, _ = create_access_token(test_settings, role="demo", session_id="sess-clear")
    headers = {"Authorization": f"Bearer {token}"}

    unauth = await async_client.delete(f"/api/v1/arena/runs?document_id={doc_id}")
    assert unauth.status_code == 401

    class _ClearSession:
        def __init__(self, *, accessible: bool) -> None:
            self._accessible = accessible
            self.executed: list[Any] = []
            self.committed = False

        async def scalar(self, _stmt: Any) -> UUID | None:
            return doc_id if self._accessible else None

        async def execute(self, stmt: Any) -> None:
            self.executed.append(stmt)

        async def commit(self) -> None:
            self.committed = True

    try:
        inaccessible_db = _ClearSession(accessible=False)

        async def _override_missing() -> AsyncIterator[AsyncSession]:
            yield inaccessible_db  # type: ignore[misc]

        test_app.dependency_overrides[get_db_session] = _override_missing
        r404 = await async_client.delete(
            f"/api/v1/arena/runs?document_id={doc_id}",
            headers=headers,
        )
        assert r404.status_code == 404
        assert inaccessible_db.executed == []

        accessible_db = _ClearSession(accessible=True)

        async def _override_ok() -> AsyncIterator[AsyncSession]:
            yield accessible_db  # type: ignore[misc]

        test_app.dependency_overrides[get_db_session] = _override_ok
        r204 = await async_client.delete(
            f"/api/v1/arena/runs?document_id={doc_id}",
            headers=headers,
        )
        assert r204.status_code == 204
        assert len(accessible_db.executed) == 1
        assert accessible_db.committed is True
    finally:
        test_app.dependency_overrides.clear()


async def test_delete_arena_run_enforces_auth_and_session_scope(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """DELETE /api/v1/arena/runs/{run_id} deletes a single accessible run and guards 401/404."""
    run_id = uuid4()
    token, _ = create_access_token(test_settings, role="demo", session_id="sess-del-one")
    headers = {"Authorization": f"Bearer {token}"}

    unauth = await async_client.delete(f"/api/v1/arena/runs/{run_id}")
    assert unauth.status_code == 401

    dummy_run = ArenaRun(
        id=run_id,
        session_id="sess-del-one",
        document_id=uuid4(),
        mode="model_comparison",
        query="Q?",
        index_a_id=uuid4(),
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
        retrieval_a={},
        response_a="A",
        response_b="B",
        metrics_a={},
        metrics_b={},
    )

    class _SingleDeleteSession:
        def __init__(self, *, run_obj: ArenaRun | None) -> None:
            self._run_obj = run_obj
            self.deleted: list[Any] = []
            self.committed = False

        async def scalar(self, _stmt: Any) -> ArenaRun | None:
            return self._run_obj

        async def delete(self, obj: Any) -> None:
            self.deleted.append(obj)

        async def commit(self) -> None:
            self.committed = True

    try:
        missing_db = _SingleDeleteSession(run_obj=None)

        async def _override_missing() -> AsyncIterator[AsyncSession]:
            yield missing_db  # type: ignore[misc]

        test_app.dependency_overrides[get_db_session] = _override_missing
        r404 = await async_client.delete(f"/api/v1/arena/runs/{run_id}", headers=headers)
        assert r404.status_code == 404
        assert missing_db.deleted == []
        assert missing_db.committed is False

        ok_db = _SingleDeleteSession(run_obj=dummy_run)

        async def _override_ok() -> AsyncIterator[AsyncSession]:
            yield ok_db  # type: ignore[misc]

        test_app.dependency_overrides[get_db_session] = _override_ok
        r204 = await async_client.delete(f"/api/v1/arena/runs/{run_id}", headers=headers)
        assert r204.status_code == 204
        assert ok_db.deleted == [dummy_run]
        assert ok_db.committed is True
    finally:
        test_app.dependency_overrides.clear()


async def test_list_arena_runs_supports_cursor_pagination(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """GET /api/v1/arena/runs supports before_created_at/before_id cursor pagination."""
    doc_id = uuid4()
    cursor_id = uuid4()
    token, _ = create_access_token(test_settings, role="demo", session_id="sess-cursor")
    headers = {"Authorization": f"Bearer {token}"}

    class _CursorSession:
        def __init__(self) -> None:
            self.statements: list[Any] = []

        async def scalars(self, stmt: Any) -> list[ArenaRun]:
            self.statements.append(stmt)
            return []

    cursor_db = _CursorSession()

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield cursor_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    try:
        r200 = await async_client.get(
            f"/api/v1/arena/runs?document_id={doc_id}&limit=11"
            f"&before_created_at=2026-12-10T20:00:00Z&before_id={cursor_id}",
            headers=headers,
        )
        assert r200.status_code == 200
        assert r200.json() == []
        assert len(cursor_db.statements) == 1
        sql_text = str(cursor_db.statements[0])
        assert "arena_runs.created_at <" in sql_text
        assert "arena_runs.id <" in sql_text

        r422 = await async_client.get(
            f"/api/v1/arena/runs?document_id={doc_id}&before_created_at=not-a-timestamp",
            headers=headers,
        )
        assert r422.status_code == 422
    finally:
        test_app.dependency_overrides.clear()


async def test_arena_service_streams_live_eval_result_and_persists_trace_scores() -> None:
    """ArenaService emits streams_done -> eval_result -> done and logs trace scores."""
    from pydantic import BaseModel

    from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle
    from chunk_me.services.evaluator import ArenaEvaluator
    from chunk_me.services.llm.base import LLMResult

    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []

    class _FakeRetrieval:
        async def retrieve(self, *_args: Any, **_kwargs: Any) -> RetrieveResponse:
            return _sample_retrieval_response(doc_id, idx_a, "semantic")

    class _FastProvider:
        async def stream(
            self,
            *,
            prompt: str,
            system_prompt: str,
            model: str,
            temperature: float = 0.2,
            max_tokens: int = 1024,
        ) -> AsyncIterator[LLMStreamEvent]:
            _ = (prompt, system_prompt, model, temperature, max_tokens)
            yield LLMStreamEvent(delta="Grounded answer [1].")
            yield LLMStreamEvent(is_final=True, input_tokens=50, output_tokens=10)

    class _FakeJudge:
        async def generate_structured[T: BaseModel](
            self,
            *,
            prompt: str,
            system_prompt: str,
            response_model: type[T],
            model: str | None = None,
            temperature: float = 0.0,
        ) -> LLMResult[T]:
            is_side_b = "(Side B" in prompt
            payload = (
                {
                    "is_abstention": False,
                    "unsupported_claims": [],
                    "notes": "Accurate.",
                    "faithfulness": 0.85,
                    "answer_relevancy": 0.88,
                    "citation_accuracy": 1.0,
                }
                if is_side_b
                else {
                    "is_abstention": False,
                    "unsupported_claims": [],
                    "notes": "Accurate.",
                    "faithfulness": 0.95,
                    "answer_relevancy": 0.90,
                    "citation_accuracy": 1.0,
                }
            )
            parsed = response_model.model_validate(payload)
            return LLMResult(
                parsed=parsed,
                raw_text=parsed.model_dump_json(),
                model=model or "gemini-3.5-flash-lite",
                input_tokens=100,
                output_tokens=40,
            )

    class _RecordingTrace(TraceHandle):
        def __init__(self) -> None:
            super().__init__(None, None, trace_id="trace-test-123")
            self.scores: list[tuple[str, float | str]] = []
            self.spans: list[str] = []

        def start_span(
            self,
            name: str,
            *,
            input_data: Any = None,
            metadata: dict[str, Any] | None = None,
        ) -> SpanHandle:
            _ = (input_data, metadata)
            self.spans.append(name)
            return SpanHandle(None)

        def start_generation(
            self,
            name: str,
            *,
            model: str,
            input_data: Any = None,
            metadata: dict[str, Any] | None = None,
        ) -> SpanHandle:
            _ = (model, input_data, metadata)
            self.spans.append(name)
            return SpanHandle(None)

        def score(
            self,
            *,
            name: str,
            value: float | str,
            data_type: Any = "NUMERIC",
            comment: str | None = None,
        ) -> None:
            _ = (data_type, comment)
            self.scores.append((name, value))

    recording_trace = _RecordingTrace()

    class _RecordingObservability(ObservabilityClient):
        def __init__(self) -> None:
            super().__init__(None)

        def start_trace(self, **_kwargs: Any) -> TraceHandle:
            return recording_trace

    service = ArenaService(
        session_factory=_make_recording_session_factory(saved_runs),
        retrieval_service=_FakeRetrieval(),  # type: ignore[arg-type]
        providers={"gemini": _FastProvider(), "openrouter": _FastProvider()},
        evaluator=ArenaEvaluator(llm_provider=_FakeJudge()),
        observability=_RecordingObservability(),
    )
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="Explain RRF",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
    )

    raw_frames = [frame async for frame in service.stream_run(req, session_id="sess-eval")]
    parsed = _parse_sse_frames("".join(raw_frames))
    event_names = [name for name, _ in parsed]

    assert "streams_done" in event_names
    assert "eval_result" in event_names
    assert "done" in event_names
    assert (
        event_names.index("streams_done")
        < event_names.index("eval_result")
        < event_names.index("done")
    )

    eval_payload = next(payload for name, payload in parsed if name == "eval_result")
    assert eval_payload["winner"] == "a"
    assert len(saved_runs) == 1
    assert saved_runs[0].eval_result is not None
    assert saved_runs[0].eval_result["winner"] == "a"
    assert saved_runs[0].langfuse_trace_id == "trace-test-123"
    assert set(recording_trace.spans) == {
        "retrieval_shared",
        "generation_a",
        "generation_b",
        "llm_judge",
    }
    assert ("winner", "a") in recording_trace.scores


async def test_arena_ablation_mode_dedup_prompt_ordering_and_retry_config() -> None:
    """mode='ablation' deduplicates shared retrieval, isolates diffs, and tracks finish_reason."""
    doc_id = uuid4()
    idx_a = uuid4()

    chunks_5 = [
        _sample_chunk(idx, f"Chunk {idx}").model_copy(update={"page_number": 5 - idx})
        for idx in range(5)
    ]
    assert [c.chunk_index for c in order_chunks_for_context(chunks_5, "relevance")] == [
        0,
        1,
        2,
        3,
        4,
    ]
    assert [c.chunk_index for c in order_chunks_for_context(chunks_5, "document_order")] == [
        4,
        3,
        2,
        1,
        0,
    ]
    assert [c.chunk_index for c in order_chunks_for_context(chunks_5, "lost_in_middle")] == [
        0,
        2,
        4,
        3,
        1,
    ]

    std_sys, plain_user = build_grounded_rag_prompt(
        "Explain",
        [chunks_5[0]],
        strict_citations=False,
        include_metadata_headers=False,
    )
    assert "[1]" not in std_sys
    assert "[1]\nChunk 0" in plain_user

    saved_runs: list[ArenaRun] = []

    class _TrackingRetrieval:
        def __init__(self) -> None:
            self.modes: list[str] = []

        async def retrieve(
            self,
            _session: AsyncSession,
            *,
            document_id: UUID,
            index_id: UUID,
            query: str,
            retrieval_mode: str = "hybrid_rrf",
            **_kwargs: Any,
        ) -> RetrieveResponse:
            _ = (document_id, query)
            self.modes.append(retrieval_mode)
            return _sample_retrieval_response(doc_id, index_id, "recursive")

    class _RecordingProvider:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        async def stream(
            self,
            *,
            prompt: str,
            system_prompt: str,
            model: str,
            temperature: float = 0.2,
            max_tokens: int = 2048,
        ) -> AsyncIterator[LLMStreamEvent]:
            self.calls.append(
                {
                    "prompt": prompt,
                    "system_prompt": system_prompt,
                    "model": model,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                }
            )
            yield LLMStreamEvent(delta="Answer")
            yield LLMStreamEvent(
                is_final=True,
                input_tokens=40,
                output_tokens=15,
                finish_reason="MAX_TOKENS",
            )

    retrieval = _TrackingRetrieval()
    provider = _RecordingProvider()
    service = ArenaService(
        session_factory=_make_recording_session_factory(saved_runs),
        retrieval_service=retrieval,  # type: ignore[arg-type]
        providers={"gemini": provider},
    )

    # Identical retrieval configs on same index -> shared retrieval (1 call)
    req_shared = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="Compare prompt strictness",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        config_a=SidePipelineConfig(strict_citations=True, temperature=0.1, max_tokens=512),
        config_b=SidePipelineConfig(strict_citations=False, temperature=0.7, max_tokens=1024),
    )
    assert req_shared.index_b_id == idx_a
    assert req_shared.model_b == "gemini-3.5-flash-lite"

    frames_shared = _parse_sse_frames(
        "".join([f async for f in service.stream_run(req_shared, session_id="s-abl")])
    )
    assert retrieval.modes == ["hybrid_rrf"]
    assert [p["side"] for n, p in frames_shared if n == "retrieval"] == ["shared"]
    metrics_map = {p["side"]: p for n, p in frames_shared if n == "metrics"}
    assert metrics_map["a"]["finish_reason"] == "MAX_TOKENS"
    assert saved_runs[0].mode == "ablation"
    assert saved_runs[0].config_a is not None
    assert saved_runs[0].config_a["max_tokens"] == 512
    assert saved_runs[0].config_b is not None
    assert saved_runs[0].config_b["strict_citations"] is False

    # Different retrieval modes on same index -> parallel dual retrieval (2 calls)
    retrieval.modes.clear()
    req_dual = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="Hybrid vs Dense",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        config_a=SidePipelineConfig(retrieval_mode="hybrid_rrf"),
        config_b=SidePipelineConfig(retrieval_mode="dense_only"),
    )
    frames_dual = _parse_sse_frames(
        "".join([f async for f in service.stream_run(req_dual, session_id="s-abl")])
    )
    assert sorted(retrieval.modes) == ["dense_only", "hybrid_rrf"]
    assert [p["side"] for n, p in frames_dual if n == "retrieval"] == ["a", "b"]


async def test_models_endpoint_exposes_supports_temperature(
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """GET /api/v1/models includes supports_temperature per catalog item."""
    token, _ = create_access_token(test_settings, role="demo", session_id="sess-models")
    resp = await async_client.get("/api/v1/models", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    by_id = {item["id"]: item for item in resp.json()}
    assert by_id["anthropic/claude-haiku-5.5"]["supports_temperature"] is False
    assert by_id["openai/gpt-5-mini"]["supports_temperature"] is False
    assert by_id["openai/gpt-4.1-mini"]["supports_temperature"] is True
    assert by_id["deepseek/deepseek-v4.1-flash"]["supports_temperature"] is True
    assert by_id["qwen/qwen3.7-flash"]["supports_temperature"] is True
    assert by_id["z-ai/glm-5.3-flash"]["supports_temperature"] is True
    assert by_id["gemini-3.5-flash-lite"]["supports_temperature"] is True


async def test_arena_benchmarks_endpoint_auth_and_response(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /api/v1/arena/benchmarks enforces auth and returns aggregated response."""
    doc_id = uuid4()
    unauth = await async_client.get(f"/api/v1/arena/benchmarks?document_id={doc_id}")
    assert unauth.status_code == 401

    stub_response = ArenaBenchmarksResponse(
        document_id=doc_id,
        total_runs=3,
        judged_runs=2,
        total_cost_usd=0.0012,
        mode_counts=ArenaModeCounts(
            model_comparison=2,
            strategy_comparison=1,
            ablation=0,
        ),
        models=[
            BenchmarkBucket(
                label="gemini-3.5-flash-lite",
                trials=2,
                wins=1,
                ties=1,
                losses=0,
                avg_ttft_ms=110.5,
                avg_total_ms=340.0,
                avg_faithfulness=0.95,
                avg_relevancy=0.9,
                total_cost_usd=0.0004,
            )
        ],
        strategies=[
            BenchmarkBucket(
                label="parent_child",
                trials=1,
                wins=1,
                ties=0,
                losses=0,
                avg_ttft_ms=120.0,
                avg_total_ms=360.0,
                avg_faithfulness=0.92,
                avg_relevancy=0.88,
                total_cost_usd=0.0002,
            )
        ],
    )

    async def _fake_query(
        _db: AsyncSession,
        *,
        document_id: UUID,
        session_id: str,
    ) -> ArenaBenchmarksResponse:
        assert document_id == doc_id
        assert session_id == "sess-bench"
        return stub_response

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield object()  # type: ignore[misc]

    monkeypatch.setattr("chunk_me.api.v1.arena._query_arena_benchmarks", _fake_query)
    test_app.dependency_overrides[get_db_session] = _override_db
    try:
        token, _ = create_access_token(test_settings, role="demo", session_id="sess-bench")
        resp = await async_client.get(
            f"/api/v1/arena/benchmarks?document_id={doc_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total_runs"] == 3
        assert body["judged_runs"] == 2
        assert body["mode_counts"]["model_comparison"] == 2
        assert body["models"][0]["label"] == "gemini-3.5-flash-lite"
        assert body["strategies"][0]["label"] == "parent_child"
    finally:
        test_app.dependency_overrides.clear()


def test_build_leaderboard_sql_includes_rerank_cost_only_when_requested() -> None:
    from chunk_me.api.v1.arena import _build_leaderboard_sql

    model_sql = _build_leaderboard_sql(
        label_a_expr="ar.model_a",
        label_b_expr="ar.model_b",
        include_rerank_cost=False,
    )
    assert "rerank_cost_usd" not in model_sql

    strategy_sql = _build_leaderboard_sql(
        label_a_expr="ar.retrieval_a->'telemetry'->>'strategy'",
        label_b_expr="ar.retrieval_b->'telemetry'->>'strategy'",
        include_rerank_cost=True,
    )
    assert "ar.retrieval_a->'telemetry'->>'rerank_cost_usd'" in strategy_sql
    assert "ar.retrieval_b->'telemetry'->>'rerank_cost_usd'" in strategy_sql


async def test_retrieval_snapshot_backward_compatibility_and_near_miss_trace_enrichment() -> None:
    """RetrievalSnapshot defaults near_miss_chunks and Arena enriches Langfuse traces safely."""
    legacy_snapshot = RetrievalSnapshot.model_validate(
        {
            "chunks": [_sample_chunk(0, "Legacy chunk").model_dump(mode="json")],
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

    from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle

    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []
    top_chunk = _sample_chunk(0, "Top evidence chunk.")
    miss_chunk = _sample_chunk(1, "Near-miss runner-up chunk.").model_copy(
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
        async def stream(
            self,
            *,
            prompt: str,
            **_kwargs: Any,
        ) -> AsyncIterator[LLMStreamEvent]:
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
        session_factory=_make_recording_session_factory(saved_runs),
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

    frames = _parse_sse_frames(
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
    from pydantic import BaseModel

    from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle
    from chunk_me.services.evaluator import ArenaEvaluator
    from chunk_me.services.llm.base import LLMResult

    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []

    chunk_a = _sample_chunk(0, "Side A dense-only evidence.")
    miss_a = _sample_chunk(1, "Side A near-miss.").model_copy(
        update={"raw_rank": 2, "final_rank": 2}
    )
    chunk_b = _sample_chunk(2, "Side B hybrid+rerank evidence.")
    miss_b = _sample_chunk(3, "Side B near-miss.").model_copy(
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
            _ = (prompt, system_prompt, temperature)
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
        session_factory=_make_recording_session_factory(saved_runs),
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


async def test_arena_logs_judge_fallback_reason_warning_and_status_message() -> None:
    """When LLM Judge falls back, Arena emits fallback_reason in SSE and logs Langfuse warning."""
    from pydantic import BaseModel

    from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle
    from chunk_me.services.evaluator import ArenaEvaluator
    from chunk_me.services.llm.base import LLMProviderError, LLMResult

    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []

    class _SimpleRetrieval:
        async def retrieve(self, *_args: Any, **_kwargs: Any) -> RetrieveResponse:
            return RetrieveResponse(
                document_id=doc_id,
                index_id=idx_a,
                query="Q?",
                chunks=[_sample_chunk(0, "Evidence.")],
                near_miss_chunks=[],
                telemetry=RetrievalTelemetry(
                    embed_ms=1.0,
                    db_search_ms=2.0,
                    rerank_ms=0.0,
                    total_ms=3.0,
                    dense_candidates=1,
                    sparse_candidates=1,
                    fused_candidates=1,
                    hydrated_candidates=1,
                    reranker_enabled=False,
                    strategy="recursive",
                ),
            )

    class _StreamingProvider:
        async def stream(self, **_kwargs: Any) -> AsyncIterator[LLMStreamEvent]:
            yield LLMStreamEvent(delta="Answer [1].")
            yield LLMStreamEvent(
                is_final=True, input_tokens=20, output_tokens=5, finish_reason="stop"
            )

    class _FailingJudge:
        async def generate_structured[T: BaseModel](
            self,
            **_kwargs: Any,
        ) -> LLMResult[T]:
            raise LLMProviderError("OpenRouter 404: No endpoints found for deepseek")

    class _ObsSpy(SpanHandle):
        def __init__(self, name: str) -> None:
            super().__init__(None)
            self.name = name
            self.output: Any = None
            self.metadata: dict[str, Any] | None = None
            self.level: str | None = None
            self.status_message: str | None = None

        def update(self, **kwargs: Any) -> None:
            if kwargs.get("output") is not None:
                self.output = kwargs["output"]
            if kwargs.get("metadata") is not None:
                self.metadata = kwargs["metadata"]
            if kwargs.get("level") is not None:
                self.level = kwargs["level"]
            if kwargs.get("status_message") is not None:
                self.status_message = kwargs["status_message"]

    class _TraceSpy(TraceHandle):
        def __init__(self) -> None:
            super().__init__(None, None, trace_id="trace-fb-1")
            self.spans: dict[str, _ObsSpy] = {}

        def start_span(self, name: str, **_kwargs: Any) -> SpanHandle:
            s = _ObsSpy(name)
            self.spans[name] = s
            return s

        def start_generation(self, name: str, **_kwargs: Any) -> SpanHandle:
            s = _ObsSpy(name)
            self.spans[name] = s
            return s

    spy_trace = _TraceSpy()

    class _ObsClient(ObservabilityClient):
        def __init__(self) -> None:
            super().__init__(None)

        def start_trace(self, **_kwargs: Any) -> TraceHandle:
            return spy_trace

    service = ArenaService(
        session_factory=_make_recording_session_factory(saved_runs),
        retrieval_service=_SimpleRetrieval(),  # type: ignore[arg-type]
        providers={"gemini": _StreamingProvider()},
        evaluator=ArenaEvaluator(
            providers={"openrouter": _FailingJudge()},
            judge_model="deepseek/deepseek-v4.1-flash",
        ),
        observability=_ObsClient(),
    )
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="Q?",
        index_a_id=idx_a,
        index_b_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash-lite",
        judge_model="deepseek/deepseek-v4.1-flash",
    )

    frames = _parse_sse_frames(
        "".join([frame async for frame in service.stream_run(req, session_id="sess-fb")])
    )
    eval_payload = next(p for n, p in frames if n == "eval_result")
    assert eval_payload["used_fallback"] is True
    assert "No endpoints found for deepseek" in eval_payload["fallback_reason"]

    judge_obs = spy_trace.spans["llm_judge"]
    assert judge_obs.level == "WARNING"
    assert judge_obs.status_message == eval_payload["fallback_reason"]
    assert judge_obs.metadata is not None
    assert judge_obs.metadata["fallback_reason"] == eval_payload["fallback_reason"]
    assert judge_obs.output["fallback_reason"] == eval_payload["fallback_reason"]


async def test_arena_run_eval_false_skips_judge_and_langfuse_span() -> None:
    """When run_eval=False, ArenaService skips ArenaEvaluator, eval_result SSE, and llm_judge."""
    from pydantic import BaseModel

    from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle
    from chunk_me.services.evaluator import ArenaEvaluator
    from chunk_me.services.llm.base import LLMResult

    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []

    class _SimpleRetrieval:
        async def retrieve(self, *_args: Any, **_kwargs: Any) -> RetrieveResponse:
            return RetrieveResponse(
                document_id=doc_id,
                index_id=idx_a,
                query="Q?",
                chunks=[_sample_chunk(0, "Evidence.")],
                near_miss_chunks=[],
                telemetry=RetrievalTelemetry(
                    embed_ms=1.0,
                    db_search_ms=2.0,
                    rerank_ms=0.0,
                    total_ms=3.0,
                    dense_candidates=1,
                    sparse_candidates=1,
                    fused_candidates=1,
                    hydrated_candidates=1,
                    reranker_enabled=False,
                    strategy="recursive",
                ),
            )

    class _StreamingProvider:
        async def stream(self, **_kwargs: Any) -> AsyncIterator[LLMStreamEvent]:
            yield LLMStreamEvent(delta="Fast answer [1].")
            yield LLMStreamEvent(
                is_final=True, input_tokens=20, output_tokens=5, finish_reason="stop"
            )

    class _UnusedJudge:
        def __init__(self) -> None:
            self.calls = 0

        async def generate_structured[T: BaseModel](
            self,
            **_kwargs: Any,
        ) -> LLMResult[T]:
            self.calls += 1
            raise AssertionError("Judge should not be called when run_eval=False")

    class _ObsSpy(SpanHandle):
        def __init__(self, name: str) -> None:
            super().__init__(None)
            self.name = name

    class _TraceSpy(TraceHandle):
        def __init__(self) -> None:
            super().__init__(None, None, trace_id="trace-noeval")
            self.spans: dict[str, _ObsSpy] = {}

        def start_span(self, name: str, **_kwargs: Any) -> SpanHandle:
            s = _ObsSpy(name)
            self.spans[name] = s
            return s

        def start_generation(self, name: str, **_kwargs: Any) -> SpanHandle:
            s = _ObsSpy(name)
            self.spans[name] = s
            return s

    spy_trace = _TraceSpy()

    class _ObsClient(ObservabilityClient):
        def __init__(self) -> None:
            super().__init__(None)

        def start_trace(self, **_kwargs: Any) -> TraceHandle:
            return spy_trace

    judge_stub = _UnusedJudge()
    service = ArenaService(
        session_factory=_make_recording_session_factory(saved_runs),
        retrieval_service=_SimpleRetrieval(),  # type: ignore[arg-type]
        providers={"gemini": _StreamingProvider()},
        evaluator=ArenaEvaluator(llm_provider=judge_stub),
        observability=_ObsClient(),
    )
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="Q?",
        index_a_id=idx_a,
        index_b_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash-lite",
        run_eval=False,
    )

    frames = _parse_sse_frames(
        "".join([frame async for frame in service.stream_run(req, session_id="sess-noeval")])
    )
    event_names = [name for name, _ in frames]
    assert "streams_done" not in event_names
    assert "eval_result" not in event_names
    assert "done" in event_names
    assert "llm_judge" not in spy_trace.spans
    assert judge_stub.calls == 0
    assert len(saved_runs) == 1
    assert saved_runs[0].eval_result is None


def test_arena_single_side_config_mirroring_and_aligned_top_k_bounds() -> None:
    """Single-side config mirrors across shared-pipeline modes and top_k max=25 aligns."""
    doc_id = uuid4()
    idx_a = uuid4()
    idx_b = uuid4()

    custom_cfg = SidePipelineConfig(top_k=25, rerank_pool_size=35, fts_mode="strict_only")
    assert custom_cfg.top_k == 25
    assert custom_cfg.rerank_pool_size == 35
    assert SidePipelineConfig(rerank_pool_size=12).retrieval_key() != custom_cfg.retrieval_key()

    req_model_a_only = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="Explain RRF",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
        top_k=25,
        config_a=custom_cfg,
    )
    assert req_model_a_only.resolved_configs() == (custom_cfg, custom_cfg)

    req_strat_b_only = ArenaStreamRequest(
        document_id=doc_id,
        mode="strategy_comparison",
        query="Explain RRF",
        index_a_id=idx_a,
        index_b_id=idx_b,
        model_a="gemini-3.5-flash-lite",
        config_b=custom_cfg,
    )
    assert req_strat_b_only.resolved_configs() == (custom_cfg, custom_cfg)

    req_retrieve = RetrieveRequest(
        query="Explain RRF", index_id=idx_a, top_k=25, rerank_pool_size=40
    )
    assert req_retrieve.top_k == 25
    assert req_retrieve.rerank_pool_size == 40

    with pytest.raises(ValidationError):
        SidePipelineConfig(top_k=26)
    with pytest.raises(ValidationError):
        RetrieveRequest(query="Explain RRF", index_id=idx_a, top_k=26)
    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="ablation",
            query="Explain RRF",
            index_a_id=idx_a,
            model_a="gemini-3.5-flash-lite",
            top_k=26,
        )


async def test_arena_forwards_rerank_pool_size_and_retry_side_run_eval_parity() -> None:
    """Arena forwards rerank_pool_size and stream_retry_side honors run_eval parity."""
    from pydantic import BaseModel

    from chunk_me.services.evaluator import ArenaEvaluator
    from chunk_me.services.llm.base import LLMResult

    doc_id = uuid4()
    idx_a = uuid4()
    seen_rerank_pool_sizes: list[int | None] = []

    class _PoolSpyRetrieval:
        async def ensure_index_ready(self, *_args: Any, **_kwargs: Any) -> None:
            return None

        async def retrieve(self, *_args: Any, **kwargs: Any) -> RetrieveResponse:
            raw_pool = kwargs.get("rerank_pool_size")
            seen_rerank_pool_sizes.append(raw_pool if isinstance(raw_pool, int) else None)
            return _sample_retrieval_response(doc_id, idx_a, "recursive")

    class _StreamingProvider:
        async def stream(self, **_kwargs: Any) -> AsyncIterator[LLMStreamEvent]:
            yield LLMStreamEvent(delta="Retry answer [1].")
            yield LLMStreamEvent(
                is_final=True, input_tokens=20, output_tokens=5, finish_reason="stop"
            )

    class _CountingJudge:
        def __init__(self) -> None:
            self.calls = 0

        async def generate_structured[T: BaseModel](
            self,
            *,
            prompt: str,
            system_prompt: str,
            response_model: type[T],
            model: str | None = None,
            temperature: float = 0.0,
        ) -> LLMResult[T]:
            _ = (prompt, system_prompt, model, temperature)
            self.calls += 1
            parsed = response_model.model_validate(
                {
                    "abstention": "none",
                    "unsupported_claims": [],
                    "missing_details": [],
                    "notes": "Grounded",
                    "faithfulness": 0.95,
                    "answer_relevancy": 0.92,
                    "citation_accuracy": 1.0,
                }
            )
            return LLMResult(
                parsed=parsed,
                raw_text="{}",
                model="gemini-3.5-flash-lite",
                input_tokens=10,
                output_tokens=10,
            )

    saved_runs: list[ArenaRun] = []
    judge_stub = _CountingJudge()
    service = ArenaService(
        session_factory=_make_recording_session_factory(saved_runs),
        retrieval_service=_PoolSpyRetrieval(),  # type: ignore[arg-type]
        providers={"gemini": _StreamingProvider()},
        evaluator=ArenaEvaluator(llm_provider=judge_stub),
    )

    # 1. Verify rerank_pool_size forwards to HybridRetrievalService.retrieve()
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="What is RRF?",
        index_a_id=idx_a,
        index_b_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        config_a=SidePipelineConfig(rerank_pool_size=42),
        config_b=SidePipelineConfig(rerank_pool_size=15),
        run_eval=False,
    )
    _ = [frame async for frame in service.stream_run(req, session_id="sess-pool")]
    assert seen_rerank_pool_sizes == [42, 15]
    assert judge_stub.calls == 0

    def _make_stored_run(
        *,
        eval_result: dict[str, Any] | None,
        error_b: str | None = None,
    ) -> ArenaRun:
        return ArenaRun(
            id=uuid4(),
            session_id="sess-retry",
            document_id=doc_id,
            mode="model_comparison",
            query="What is RRF?",
            index_a_id=idx_a,
            index_b_id=None,
            model_a="gemini-3.5-flash-lite",
            model_b="gemini-3.5-flash-lite",
            retrieval_a=_sample_retrieval_response(doc_id, idx_a, "recursive").model_dump(
                mode="json", exclude={"document_id", "index_id", "query"}
            ),
            retrieval_b=None,
            response_a="Side A [1].",
            response_b="" if error_b else "Side B [1].",
            metrics_a={
                "side": "a",
                "model": "gemini-3.5-flash-lite",
                "ttft_ms": 20.0,
                "total_ms": 50.0,
                "input_tokens": 20,
                "output_tokens": 5,
                "cost_usd": 0.0,
                "error": None,
            },
            metrics_b={
                "side": "b",
                "model": "gemini-3.5-flash-lite",
                "ttft_ms": None if error_b else 20.0,
                "total_ms": 50.0,
                "input_tokens": 0 if error_b else 20,
                "output_tokens": 0 if error_b else 5,
                "cost_usd": 0.0,
                "error": error_b,
            },
            eval_result=eval_result,
            created_at=datetime.now(tz=UTC),
        )

    def _make_retry_service(run_row: ArenaRun) -> ArenaService:
        class _RunSession:
            async def scalar(self, _stmt: Any) -> ArenaRun:
                return run_row

            async def commit(self) -> None:
                return None

        @asynccontextmanager
        async def _ctx() -> AsyncIterator[Any]:
            yield _RunSession()

        return ArenaService(
            session_factory=_ctx,  # type: ignore[arg-type]
            retrieval_service=_PoolSpyRetrieval(),  # type: ignore[arg-type]
            providers={"gemini": _StreamingProvider()},
            evaluator=ArenaEvaluator(llm_provider=judge_stub),
        )

    # 2. run_eval=False skips judge and clears stale eval_result
    stale_eval = {"winner": "a", "reasoning": "old"}
    run_clear = _make_stored_run(eval_result=stale_eval)
    frames_no_eval = _parse_sse_frames(
        "".join(
            [
                f
                async for f in _make_retry_service(run_clear).stream_retry_side(
                    run_id=run_clear.id,
                    request=ArenaRetrySideRequest(side="b", run_eval=False),
                    session_id="sess-retry",
                )
            ]
        )
    )
    assert "eval_result" not in [name for name, _ in frames_no_eval]
    assert run_clear.eval_result is None
    assert judge_stub.calls == 0

    # 3. Omitted run_eval skips judge when original run succeeded without eval
    run_unjudged_ok = _make_stored_run(eval_result=None, error_b=None)
    frames_omitted_skip = _parse_sse_frames(
        "".join(
            [
                f
                async for f in _make_retry_service(run_unjudged_ok).stream_retry_side(
                    run_id=run_unjudged_ok.id,
                    request=ArenaRetrySideRequest(side="b"),
                    session_id="sess-retry",
                )
            ]
        )
    )
    assert "eval_result" not in [name for name, _ in frames_omitted_skip]
    assert judge_stub.calls == 0

    # 4. Omitted run_eval runs judge when recovering a failed side
    run_failed_b = _make_stored_run(eval_result=None, error_b="429 rate limit")
    frames_recover_eval = _parse_sse_frames(
        "".join(
            [
                f
                async for f in _make_retry_service(run_failed_b).stream_retry_side(
                    run_id=run_failed_b.id,
                    request=ArenaRetrySideRequest(side="b"),
                    session_id="sess-retry",
                )
            ]
        )
    )
    assert "eval_result" in [name for name, _ in frames_recover_eval]
    assert run_failed_b.eval_result is not None
    assert judge_stub.calls == 2

    # 5. Explicit run_eval=True runs judge even on previously unjudged healthy run
    run_explicit_eval = _make_stored_run(eval_result=None, error_b=None)
    frames_explicit_eval = _parse_sse_frames(
        "".join(
            [
                f
                async for f in _make_retry_service(run_explicit_eval).stream_retry_side(
                    run_id=run_explicit_eval.id,
                    request=ArenaRetrySideRequest(side="b", run_eval=True),
                    session_id="sess-retry",
                )
            ]
        )
    )
    assert "eval_result" in [name for name, _ in frames_explicit_eval]
    assert run_explicit_eval.eval_result is not None
    assert judge_stub.calls == 4

    # 6. Retry preserves stored retrieval fields and applies request.temperature over request.config
    run_preserve = _make_stored_run(eval_result=None, error_b=None)
    run_preserve.config_b = SidePipelineConfig(
        retrieval_mode="sparse_only",
        top_k=9,
        use_reranker=False,
        fts_mode="strict_only",
        rerank_pool_size=45,
        temperature=0.2,
        strict_citations=True,
    ).model_dump(mode="json")
    _ = [
        f
        async for f in _make_retry_service(run_preserve).stream_retry_side(
            run_id=run_preserve.id,
            request=ArenaRetrySideRequest(
                side="b",
                run_eval=False,
                temperature=0.9,
                config=SidePipelineConfig(
                    retrieval_mode="dense_only",
                    top_k=3,
                    use_reranker=True,
                    fts_mode="always_or",
                    rerank_pool_size=10,
                    temperature=0.4,
                    max_tokens=1024,
                    strict_citations=False,
                    include_metadata_headers=False,
                ),
            ),
            session_id="sess-retry",
        )
    ]
    assert run_preserve.config_b is not None
    assert run_preserve.config_b["retrieval_mode"] == "sparse_only"
    assert run_preserve.config_b["top_k"] == 9
    assert run_preserve.config_b["use_reranker"] is False
    assert run_preserve.config_b["fts_mode"] == "strict_only"
    assert run_preserve.config_b["rerank_pool_size"] == 45
    assert run_preserve.config_b["temperature"] == 0.9
    assert run_preserve.config_b["max_tokens"] == 1024
    assert run_preserve.config_b["strict_citations"] is False
    assert run_preserve.config_b["include_metadata_headers"] is False


async def test_arena_langfuse_trace_names_and_full_config_propagation() -> None:
    """Arena traces use descriptive names and forward index, pipeline, judge, and batch configs."""
    from types import SimpleNamespace

    from pydantic import BaseModel

    from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle
    from chunk_me.schemas.chunking import ParentChildConfig, RecursiveConfig
    from chunk_me.services.evaluator import ArenaEvaluator
    from chunk_me.services.llm.base import LLMResult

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

    class _RichSession(_RecordingSession):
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
        _candidate_multiplier = 4
        _min_candidates = 30
        _rerank_pool_multiplier = 3
        _min_rerank_pool = 20

        async def retrieve(self, *_args: Any, **kwargs: Any) -> RetrieveResponse:
            target_idx = kwargs["index_id"]
            strat = "parent_child" if target_idx == idx_a else "recursive"
            return RetrieveResponse(
                document_id=doc_id,
                index_id=target_idx,
                query=kwargs["query"],
                chunks=[_sample_chunk(0, f"Chunk from {strat}.")],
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


async def test_arena_service_flags_empty_length_limited_stream_and_preserves_tokens() -> None:
    """Empty stream ending with finish_reason='length' emits error SSE while preserving usage."""
    doc_id = uuid4()
    idx_a = uuid4()
    idx_b = uuid4()
    saved_runs: list[ArenaRun] = []

    retrieval = _FakeRetrievalService(
        {
            idx_a: _sample_retrieval_response(doc_id, idx_a, "markdown"),
            idx_b: _sample_retrieval_response(doc_id, idx_b, "recursive"),
        }
    )

    class _HiddenReasoningExhaustionProvider:
        async def stream(
            self,
            *,
            prompt: str,
            system_prompt: str,
            model: str,
            temperature: float = 0.2,
            max_tokens: int = 1024,
        ) -> AsyncIterator[LLMStreamEvent]:
            _ = (system_prompt, model, temperature, max_tokens)
            if "markdown index" in prompt:
                yield LLMStreamEvent(delta="Healthy Side A [1].")
                yield LLMStreamEvent(
                    is_final=True,
                    input_tokens=6640,
                    output_tokens=400,
                    finish_reason="stop",
                )
                return
            yield LLMStreamEvent(
                is_final=True,
                input_tokens=6665,
                output_tokens=4096,
                finish_reason="length",
            )

    service = ArenaService(
        session_factory=_make_recording_session_factory(saved_runs),
        retrieval_service=retrieval,  # type: ignore[arg-type]
        providers={"openrouter": _HiddenReasoningExhaustionProvider()},
    )
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="strategy_comparison",
        query="Why did unemployment edge down?",
        index_a_id=idx_a,
        index_b_id=idx_b,
        model_a="deepseek/deepseek-v4.1-flash",
        model_b="deepseek/deepseek-v4.1-flash",
        config_a=SidePipelineConfig(max_tokens=4096),
        config_b=SidePipelineConfig(max_tokens=4096),
        run_eval=False,
    )

    raw_frames = [frame async for frame in service.stream_run(req, session_id="sess-empty-len")]
    parsed = _parse_sse_frames("".join(raw_frames))

    errors = [(p["side"], p["message"]) for n, p in parsed if n == "error"]
    assert len(errors) == 1
    assert errors[0][0] == "b"
    assert "max_tokens (4096)" in errors[0][1]

    metrics_by_side = {p["side"]: p for n, p in parsed if n == "metrics"}
    assert metrics_by_side["a"]["error"] is None
    assert metrics_by_side["b"]["error"] == errors[0][1]
    assert metrics_by_side["b"]["finish_reason"] == "length"
    assert metrics_by_side["b"]["input_tokens"] == 6665
    assert metrics_by_side["b"]["output_tokens"] == 4096
    assert metrics_by_side["b"]["cost_usd"] > 0

    assert len(saved_runs) == 1
    assert saved_runs[0].response_a == "Healthy Side A [1]."
    assert saved_runs[0].response_b == ""
    assert saved_runs[0].metrics_b["error"] == errors[0][1]
    assert saved_runs[0].metrics_b["output_tokens"] == 4096


def test_build_leaderboard_sql_uses_mode_bind_parameter() -> None:
    from chunk_me.api.v1.arena import _build_leaderboard_sql

    sql = _build_leaderboard_sql(
        label_a_expr="ar.model_a",
        label_b_expr="ar.model_b",
        include_rerank_cost=True,
    )
    assert sql.count("AND ar.mode = :mode") == 2
    assert "'{mode}'" not in sql


async def test_arena_expect_abstention_tags_langfuse_and_persists_rubric() -> None:
    """ArenaService forwards expect_abstention to Langfuse trace, evaluator, and retry_side."""
    from chunk_me.services.evaluator import ArenaEvaluator

    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []
    recorded_traces: list[dict[str, Any]] = []

    class _SpySpan:
        def update(self, **_kwargs: Any) -> None:
            return None

        def end(self) -> None:
            return None

    class _SpyTrace:
        trace_id = "trace-abst-1"

        def start_span(self, *_args: Any, **_kwargs: Any) -> _SpySpan:
            return _SpySpan()

        def start_generation(self, *_args: Any, **_kwargs: Any) -> _SpySpan:
            return _SpySpan()

        def score(self, **_kwargs: Any) -> None:
            return None

        def update(self, **_kwargs: Any) -> None:
            return None

        def end(self) -> None:
            return None

    class _SpyObservability:
        def start_trace(
            self,
            *,
            name: str,
            session_id: str | None = None,
            tags: list[str] | None = None,
            metadata: dict[str, Any] | None = None,
            input_data: Any = None,
        ) -> _SpyTrace:
            recorded_traces.append(
                {
                    "name": name,
                    "session_id": session_id,
                    "tags": list(tags or []),
                    "metadata": dict(metadata or {}),
                    "input": dict(input_data or {}),
                }
            )
            return _SpyTrace()

        async def resolve_trace_url(self, trace_id: str) -> str:
            return f"https://langfuse.test/traces/{trace_id}"

    class _AbstainingJudge:
        async def generate_structured(
            self,
            *,
            prompt: str,
            system_prompt: str,
            response_model: type[Any],
            model: str | None = None,
            temperature: float = 0.0,
        ) -> Any:
            _ = (prompt, temperature)
            assert "ABSTENTION PROBE" in system_prompt
            from chunk_me.services.llm.base import LLMResult

            parsed = response_model.model_validate(
                {
                    "abstention": "full" if "(Side A" in prompt else "partial",
                    "unsupported_claims": [],
                    "missing_details": [],
                    "notes": "Honestly abstained.",
                    "faithfulness": 1.0,
                    "answer_relevancy": 0.1 if "(Side A" in prompt else 0.45,
                    "citation_accuracy": 1.0,
                }
            )
            return LLMResult(
                parsed=parsed,
                raw_text=parsed.model_dump_json(),
                model=model or "gemini-3.5-flash-lite",
                input_tokens=50,
                output_tokens=30,
            )

    retrieval = _FakeRetrievalService(
        {idx_a: _sample_retrieval_response(doc_id, idx_a, "parent_child")}
    )
    provider = _FakeStreamingProvider(
        {
            "gemini-3.5-flash-lite": ["I do not have Texas data [1]."],
            "openai/gpt-4.1-mini": ["Texas data is missing from the context [1]."],
        }
    )
    service = ArenaService(
        session_factory=_make_recording_session_factory(saved_runs),
        retrieval_service=retrieval,  # type: ignore[arg-type]
        providers={"gemini": provider, "openrouter": provider},
        evaluator=ArenaEvaluator(llm_provider=_AbstainingJudge()),
        observability=_SpyObservability(),  # type: ignore[arg-type]
    )

    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="What was the Texas unemployment rate?",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
        expect_abstention=True,
    )
    raw_frames = [frame async for frame in service.stream_run(req, session_id="sess-abst")]
    parsed = _parse_sse_frames("".join(raw_frames))
    eval_payload = next(payload for name, payload in parsed if name == "eval_result")
    assert eval_payload["rubric"] == "abstention"
    assert eval_payload["winner"] == "tie"
    assert eval_payload["side_a"]["abstained"] is True
    assert eval_payload["side_b"]["abstained"] is True
    assert eval_payload["side_a"]["answer_relevancy"] == 1.0
    assert eval_payload["side_b"]["answer_relevancy"] == 1.0

    assert len(recorded_traces) == 1
    assert "abstention_probe" in recorded_traces[0]["tags"]
    assert recorded_traces[0]["metadata"]["expect_abstention"] is True
    assert recorded_traces[0]["input"]["expect_abstention"] is True

    # Retry side preserves expect_abstention from stored eval_result.rubric == "abstention"
    stored_run = saved_runs[0]

    class _RetrySession:
        async def scalar(self, _stmt: Any) -> ArenaRun | None:
            return stored_run

        async def commit(self) -> None:
            return None

    @asynccontextmanager
    async def _retry_session_factory() -> AsyncIterator[Any]:
        yield _RetrySession()

    retry_service = ArenaService(
        session_factory=_retry_session_factory,  # type: ignore[arg-type]
        retrieval_service=retrieval,  # type: ignore[arg-type]
        providers={"gemini": provider, "openrouter": provider},
        evaluator=ArenaEvaluator(llm_provider=_AbstainingJudge()),
        observability=_SpyObservability(),  # type: ignore[arg-type]
    )
    retry_frames = [
        frame
        async for frame in retry_service.stream_retry_side(
            run_id=stored_run.id,
            request=ArenaRetrySideRequest(side="b"),
            session_id="sess-abst",
        )
    ]
    retry_eval = next(
        payload
        for name, payload in _parse_sse_frames("".join(retry_frames))
        if name == "eval_result"
    )
    assert retry_eval["rubric"] == "abstention"
    assert retry_eval["winner"] == "tie"
    assert "abstention_probe" in recorded_traces[1]["tags"]
    assert recorded_traces[1]["metadata"]["expect_abstention"] is True


async def test_arena_records_judge_spend_and_sanitizes_sse_errors() -> None:
    """Judge LLM spend is recorded in DailyBudgetTracker and SSE error events redact secrets."""
    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []

    class _TrackingBudget:
        def __init__(self) -> None:
            self.recorded: list[float] = []

        async def reserve(self, estimate_usd: float) -> Any:
            return SimpleNamespace(
                allowed=True,
                key="budget:daily:test",
                reserved_usd=estimate_usd,
                spent_usd=0.0,
                cap_usd=5.0,
                date_utc="2026-12-18",
                unavailable=False,
            )

        async def reconcile(self, _reservation: Any, *, actual_usd: float) -> float:
            return actual_usd

        async def record_spend(self, amount_usd: float) -> float:
            self.recorded.append(amount_usd)
            return amount_usd

    class _FailingProvider:
        async def stream(self, **_kwargs: Any) -> AsyncIterator[LLMStreamEvent]:
            if _kwargs.get("_never"):  # pragma: no cover
                yield LLMStreamEvent(delta="", is_final=True)
            raise RuntimeError("Upstream failed with Bearer sk-secret-token-1234567890")

    class _WorkingProvider:
        async def stream(self, **_kwargs: Any) -> AsyncIterator[LLMStreamEvent]:
            yield LLMStreamEvent(delta="Grounded answer [1].", is_final=False)
            yield LLMStreamEvent(
                delta="",
                is_final=True,
                input_tokens=100,
                output_tokens=20,
                finish_reason="stop",
            )

    class _PricedJudge:
        async def generate_structured(
            self,
            *,
            prompt: str,
            system_prompt: str,
            response_model: type[Any],
            model: str | None = None,
            temperature: float = 0.0,
        ) -> Any:
            _ = (prompt, system_prompt, temperature)
            from chunk_me.services.llm.base import LLMResult

            parsed = response_model(
                abstention="none",
                unsupported_claims=[],
                missing_details=[],
                notes="Grounded.",
                faithfulness=1.0,
                answer_relevancy=1.0,
                citation_accuracy=1.0,
            )
            return LLMResult(
                parsed=parsed,
                raw_text=parsed.model_dump_json(),
                model=model or "gemini-3.5-flash-lite",
                input_tokens=1000,
                output_tokens=200,
            )

    class _SimpleRetrieval:
        async def retrieve(self, *_args: Any, **_kwargs: Any) -> RetrieveResponse:
            return _sample_retrieval_response(doc_id, idx_a, "recursive")

    budget = _TrackingBudget()
    from chunk_me.services.evaluator import ArenaEvaluator

    service = ArenaService(
        session_factory=_make_recording_session_factory(saved_runs),
        retrieval_service=_SimpleRetrieval(),  # type: ignore[arg-type]
        providers={
            "gemini": _WorkingProvider(),
            "openrouter": _FailingProvider(),
        },
        evaluator=ArenaEvaluator(llm_provider=_PricedJudge()),
        budget_tracker=budget,  # type: ignore[arg-type]
    )

    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="What is RRF?",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
    )
    frames = _parse_sse_frames(
        "".join([frame async for frame in service.stream_run(req, session_id="sess-budget")])
    )
    error_events = [payload for name, payload in frames if name == "error"]
    assert len(error_events) == 1
    assert "sk-secret-token-1234567890" not in error_events[0]["message"]
    assert "[REDACTED]" in error_events[0]["message"]
    assert len(budget.recorded) == 1
    assert budget.recorded[0] > 0.0


async def test_arena_service_persists_batch_metadata_on_arena_run() -> None:
    saved_runs: list[ArenaRun] = []
    doc_id = uuid4()
    idx_a = uuid4()

    class _SimpleProvider:
        async def stream(self, **_kwargs: Any) -> AsyncIterator[LLMStreamEvent]:
            yield LLMStreamEvent(delta="Answer [1].", is_final=False)
            yield LLMStreamEvent(
                delta="",
                is_final=True,
                input_tokens=50,
                output_tokens=10,
                finish_reason="stop",
            )

    class _SimpleRetrieval:
        async def retrieve(self, *_args: Any, **_kwargs: Any) -> RetrieveResponse:
            return _sample_retrieval_response(doc_id, idx_a, "recursive")

    service = ArenaService(
        session_factory=_make_recording_session_factory(saved_runs),
        retrieval_service=_SimpleRetrieval(),  # type: ignore[arg-type]
        providers={"gemini": _SimpleProvider()},
    )
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="What is chunking?",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash-lite",
        run_eval=False,
        batch_id="batch-abc123",
        batch_index=1,
        batch_size=5,
    )
    _ = [frame async for frame in service.stream_run(req, session_id="sess-batch")]

    assert len(saved_runs) == 1
    persisted = saved_runs[0]
    assert persisted.batch_id == "batch-abc123"
    assert persisted.batch_index == 1
    assert persisted.batch_size == 5
    parsed = ArenaRunRead.model_validate(persisted)
    assert parsed.batch_id == "batch-abc123"
    assert parsed.batch_index == 1
    assert parsed.batch_size == 5
