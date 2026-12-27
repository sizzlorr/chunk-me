"""Shared strictly typed fixtures, SSE parser, spies, and stubs for Arena unit tests."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.db.models import ArenaRun
from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle
from chunk_me.schemas.retrieval import RetrievalTelemetry, RetrievedChunk, RetrieveResponse
from chunk_me.services.llm.base import LLMStreamEvent
from chunk_me.services.retrieval import IndexNotFoundError


def parse_sse_frames(raw_sse: str) -> list[tuple[str, dict[str, Any]]]:
    """Parse raw SSE wire format into (event_name, json_payload) pairs."""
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


def sample_chunk(
    chunk_index: int = 0,
    text: str = "Hybrid RRF chunk.",
    *,
    rerank_score: float | None = 0.96,
    page_number: int = 1,
    section_path: str = "Overview",
) -> RetrievedChunk:
    """Build a minimal RetrievedChunk fixture for Arena tests."""
    cid = uuid4()
    return RetrievedChunk(
        chunk_id=cid,
        source_chunk_id=cid,
        chunk_level="standard",
        chunk_index=chunk_index,
        content=text,
        token_count=6,
        page_number=page_number,
        section_path=section_path,
        dense_score=0.91,
        sparse_score=0.45,
        rrf_score=0.032,
        rerank_score=rerank_score,
        raw_rank=chunk_index + 1,
        final_rank=chunk_index + 1,
    )


def sample_retrieval_response(
    doc_id: UUID,
    index_id: UUID,
    strategy: str,
    *,
    text: str | None = None,
    reranker_enabled: bool = True,
    rerank_cost_usd: float = 0.0,
    reranker_model: str | None = None,
    near_miss_chunks: list[RetrievedChunk] | None = None,
) -> RetrieveResponse:
    """Build a minimal RetrieveResponse fixture for Arena tests."""
    return RetrieveResponse(
        document_id=doc_id,
        index_id=index_id,
        query="What is RRF?",
        chunks=[sample_chunk(0, text or f"Evidence from {strategy} index.")],
        near_miss_chunks=list(near_miss_chunks or []),
        telemetry=RetrievalTelemetry(
            embed_ms=5.0,
            db_search_ms=8.0,
            rerank_ms=10.0 if reranker_enabled else 0.0,
            total_ms=23.0,
            dense_candidates=5,
            sparse_candidates=3,
            fused_candidates=6,
            hydrated_candidates=6,
            reranker_enabled=reranker_enabled,
            rerank_cost_usd=rerank_cost_usd,
            reranker_model=reranker_model,
            strategy=strategy,
        ),
    )


class FakeRetrievalService:
    """Stub retrieval service returning pre-seeded RetrieveResponse values by index ID."""

    def __init__(
        self,
        responses_by_index: dict[UUID, RetrieveResponse] | None = None,
        *,
        default_response: RetrieveResponse | None = None,
        response_factory: Callable[..., RetrieveResponse] | None = None,
    ) -> None:
        self._responses_by_index = responses_by_index or {}
        self._default_response = default_response
        self._response_factory = response_factory
        self.calls: list[UUID] = []
        self.call_kwargs: list[dict[str, Any]] = []

    async def ensure_index_ready(
        self,
        _session: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        session_id: str | None,
    ) -> None:
        _ = (document_id, session_id)
        if (
            self._default_response is None
            and self._response_factory is None
            and index_id not in self._responses_by_index
        ):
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
        **extra: object,
    ) -> RetrieveResponse:
        self.calls.append(index_id)
        kwargs: dict[str, Any] = {
            "document_id": document_id,
            "index_id": index_id,
            "query": query,
            "top_k": top_k,
            "use_reranker": use_reranker,
            "rrf_k": rrf_k,
            "session_id": session_id,
            **extra,
        }
        self.call_kwargs.append(kwargs)
        await asyncio.sleep(0)
        if self._response_factory is not None:
            return self._response_factory(**kwargs)
        if index_id in self._responses_by_index:
            return self._responses_by_index[index_id]
        if self._default_response is not None:
            return self._default_response
        raise IndexNotFoundError(f"Missing index {index_id}")


class FakeStreamingProvider:
    """Stub streaming LLM provider yielding scripted deltas or raising scripted errors."""

    def __init__(
        self,
        script_by_model: dict[str, list[str | Exception]] | None = None,
        *,
        default_script: list[str | Exception] | None = None,
        input_tokens: int = 100,
        output_tokens: int = 20,
        finish_reason: str = "stop",
    ) -> None:
        self._script_by_model = script_by_model or {}
        self._default_script = default_script
        self._input_tokens = input_tokens
        self._output_tokens = output_tokens
        self._finish_reason = finish_reason
        self.prompts: list[str] = []
        self.system_prompts: list[str] = []

    async def stream(
        self,
        *,
        prompt: str,
        system_prompt: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> AsyncIterator[LLMStreamEvent]:
        _ = (temperature, max_tokens)
        self.prompts.append(prompt)
        self.system_prompts.append(system_prompt)
        steps = self._script_by_model.get(model, self._default_script)
        assert steps is not None, f"No script configured for model {model!r}"
        for item in steps:
            await asyncio.sleep(0)
            if isinstance(item, Exception):
                raise item
            yield LLMStreamEvent(delta=item)
        yield LLMStreamEvent(
            is_final=True,
            input_tokens=self._input_tokens,
            output_tokens=self._output_tokens,
            finish_reason=self._finish_reason,
        )


class SpySpan(SpanHandle):
    """Unified observability span spy recording metadata, usage, cost, level, and timing."""

    def __init__(
        self,
        *,
        obs_type: str = "span",
        name: str = "",
        model: str | None = None,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(None)
        self.obs_type = obs_type
        self.name = name
        self.model = model
        self.input_data = input_data
        self.metadata: dict[str, Any] = dict(metadata or {})
        self.output: Any = None
        self.level: str | None = None
        self.status_message: str | None = None
        self.completion_start_time: datetime | None = None
        self.usage_details: dict[str, int] | None = None
        self.cost_details: dict[str, float] | None = None
        self.ended = False
        self.updates: list[dict[str, Any]] = []

    def update(
        self,
        *,
        output: Any = None,
        metadata: dict[str, Any] | None = None,
        model: str | None = None,
        completion_start_time: datetime | None = None,
        usage_details: dict[str, int] | None = None,
        cost_details: dict[str, float] | None = None,
        level: Literal["DEBUG", "DEFAULT", "WARNING", "ERROR"] | None = None,
        status_message: str | None = None,
    ) -> None:
        kwargs: dict[str, Any] = {}
        if output is not None:
            kwargs["output"] = output
            self.output = output
        if metadata is not None:
            kwargs["metadata"] = metadata
            self.metadata.update(metadata)
        if model is not None:
            kwargs["model"] = model
            self.model = model
        if completion_start_time is not None:
            kwargs["completion_start_time"] = completion_start_time
            self.completion_start_time = completion_start_time
        if usage_details is not None:
            kwargs["usage_details"] = usage_details
            self.usage_details = usage_details
        if cost_details is not None:
            kwargs["cost_details"] = cost_details
            self.cost_details = cost_details
        if level is not None:
            kwargs["level"] = level
            self.level = level
        if status_message is not None:
            kwargs["status_message"] = status_message
            self.status_message = status_message
        self.updates.append(kwargs)

    def end(self) -> None:
        self.ended = True


class SpyTrace(TraceHandle):
    """Unified observability trace spy capturing spans, generations, tags, and scores."""

    def __init__(
        self,
        *,
        trace_id: str | None = None,
        name: str = "",
        session_id: str | None = None,
        user_id: str | None = None,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
        tags: list[str] | None = None,
    ) -> None:
        super().__init__(None, None, trace_id=trace_id or f"trace-{uuid4().hex[:12]}")
        self.name = name
        self.session_id = session_id
        self.user_id = user_id
        self.input_data = input_data
        self.output: Any = None
        self.metadata: dict[str, Any] = dict(metadata or {})
        self.tags: list[str] = list(tags or [])
        self.level: str | None = None
        self.status_message: str | None = None
        self.spans: list[SpySpan] = []
        self.generations: list[SpySpan] = []
        self.scores: list[dict[str, Any]] = []
        self.updates: list[dict[str, Any]] = []
        self.ended = False

    def update(
        self,
        *,
        output: Any = None,
        metadata: dict[str, Any] | None = None,
        level: Literal["DEBUG", "DEFAULT", "WARNING", "ERROR"] | None = None,
        status_message: str | None = None,
    ) -> None:
        kwargs: dict[str, Any] = {}
        if output is not None:
            kwargs["output"] = output
            self.output = output
        if metadata is not None:
            kwargs["metadata"] = metadata
            self.metadata.update(metadata)
        if level is not None:
            kwargs["level"] = level
            self.level = level
        if status_message is not None:
            kwargs["status_message"] = status_message
            self.status_message = status_message
        self.updates.append(kwargs)

    def start_span(
        self,
        name: str,
        *,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> SpanHandle:
        span = SpySpan(obs_type="span", name=name, input_data=input_data, metadata=metadata)
        self.spans.append(span)
        return span

    def start_generation(
        self,
        name: str,
        *,
        model: str,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> SpanHandle:
        gen = SpySpan(
            obs_type="generation",
            name=name,
            model=model,
            input_data=input_data,
            metadata=metadata,
        )
        self.generations.append(gen)
        return gen

    def score(
        self,
        *,
        name: str,
        value: float | str,
        data_type: Literal["NUMERIC", "CATEGORICAL"] = "NUMERIC",
        comment: str | None = None,
    ) -> None:
        self.scores.append(
            {"name": name, "value": value, "data_type": data_type, "comment": comment}
        )

    def end(self) -> None:
        self.ended = True


class SpyObservability(ObservabilityClient):
    """Unified observability client spy recording all created traces."""

    def __init__(self, *, enabled: bool = True) -> None:
        super().__init__(None)
        self._spy_enabled = enabled
        self.traces: list[SpyTrace] = []

    @property
    def enabled(self) -> bool:
        return self._spy_enabled

    async def resolve_trace_url(self, trace_id: str | None) -> str | None:
        return f"https://langfuse.test/traces/{trace_id}" if trace_id else None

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
        trace = SpyTrace(
            name=name,
            session_id=session_id,
            user_id=user_id,
            input_data=input_data,
            metadata=metadata,
            tags=tags,
        )
        self.traces.append(trace)
        return trace


def make_arena_run(
    *,
    run_id: UUID | None = None,
    session_id: str = "sess-1",
    document_id: UUID | None = None,
    mode: Literal["model_comparison", "strategy_comparison", "ablation"] = "model_comparison",
    query: str = "What is RRF?",
    index_a_id: UUID | None = None,
    index_b_id: UUID | None = None,
    model_a: str = "gemini-3.5-flash-lite",
    model_b: str = "gemini-3.5-flash",
    retrieval_a: dict[str, Any] | None = None,
    retrieval_b: dict[str, Any] | None = None,
    response_a: str = "Answer A [1].",
    response_b: str = "Answer B [1].",
    metrics_a: dict[str, Any] | None = None,
    metrics_b: dict[str, Any] | None = None,
    eval_result: dict[str, Any] | None = None,
    config_a: dict[str, Any] | None = None,
    config_b: dict[str, Any] | None = None,
) -> ArenaRun:
    """Build a detached ArenaRun ORM object with sensible defaults for unit tests."""
    doc_id = document_id or uuid4()
    idx_a = index_a_id or uuid4()
    default_retrieval = sample_retrieval_response(doc_id, idx_a, "recursive").model_dump(
        mode="json", exclude={"document_id", "index_id", "query"}
    )
    return ArenaRun(
        id=run_id or uuid4(),
        session_id=session_id,
        document_id=doc_id,
        mode=mode,
        query=query,
        index_a_id=idx_a,
        index_b_id=index_b_id,
        model_a=model_a,
        model_b=model_b,
        retrieval_a=retrieval_a if retrieval_a is not None else default_retrieval,
        retrieval_b=retrieval_b,
        response_a=response_a,
        response_b=response_b,
        metrics_a=metrics_a
        if metrics_a is not None
        else {
            "side": "a",
            "model": model_a,
            "ttft_ms": 50.0,
            "total_ms": 200.0,
            "input_tokens": 100,
            "output_tokens": 20,
            "cost_usd": 0.0001,
            "error": None,
        },
        metrics_b=metrics_b
        if metrics_b is not None
        else {
            "side": "b",
            "model": model_b,
            "ttft_ms": 60.0,
            "total_ms": 240.0,
            "input_tokens": 100,
            "output_tokens": 20,
            "cost_usd": 0.0002,
            "error": None,
        },
        eval_result=eval_result,
        config_a=config_a,
        config_b=config_b,
    )


class RecordingSession:
    """In-memory async session stub capturing added ArenaRun rows and serving a stored run."""

    def __init__(
        self,
        saved_runs: list[ArenaRun] | None = None,
        *,
        existing_run: ArenaRun | None = None,
    ) -> None:
        self._saved_runs = saved_runs if saved_runs is not None else []
        self._existing_run = existing_run

    def add(self, obj: Any) -> None:
        if isinstance(obj, ArenaRun):
            self._saved_runs.append(obj)

    async def scalar(self, _stmt: Any) -> Any:
        return self._existing_run

    async def commit(self) -> None:
        return None


def make_recording_session_factory(
    saved_runs: list[ArenaRun] | None = None,
    *,
    existing_run: ArenaRun | None = None,
) -> Any:
    """Build an async context-manager session factory backed by RecordingSession."""

    @asynccontextmanager
    async def _ctx() -> AsyncIterator[Any]:
        yield RecordingSession(saved_runs, existing_run=existing_run)

    return _ctx
