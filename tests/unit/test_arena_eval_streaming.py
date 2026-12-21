"""Unit tests for live eval streaming, judge fallback logging, run_eval=False, and abstention."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import uuid4

from pydantic import BaseModel

from chunk_me.db.models import ArenaRun
from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle
from chunk_me.schemas.arena import ArenaRetrySideRequest, ArenaStreamRequest
from chunk_me.schemas.retrieval import RetrievalTelemetry, RetrieveResponse
from chunk_me.services.arena import ArenaService
from chunk_me.services.evaluator import ArenaEvaluator
from chunk_me.services.llm.base import LLMProviderError, LLMResult, LLMStreamEvent
from tests.unit.arena_fixtures import (
    FakeRetrievalService,
    FakeStreamingProvider,
    make_recording_session_factory,
    parse_sse_frames,
    sample_chunk,
    sample_retrieval_response,
)


async def test_arena_service_streams_live_eval_result_and_persists_trace_scores() -> None:
    """ArenaService emits streams_done -> eval_result -> done and logs trace scores."""
    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []

    class _FakeRetrieval:
        async def retrieve(self, *_args: Any, **_kwargs: Any) -> RetrieveResponse:
            return sample_retrieval_response(doc_id, idx_a, "semantic")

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
            _ = (system_prompt, temperature)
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
        session_factory=make_recording_session_factory(saved_runs),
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
    parsed = parse_sse_frames("".join(raw_frames))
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


async def test_arena_logs_judge_fallback_reason_warning_and_status_message() -> None:
    """When LLM Judge falls back, Arena emits fallback_reason in SSE and logs Langfuse warning."""
    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []

    class _SimpleRetrieval:
        async def retrieve(self, *_args: Any, **_kwargs: Any) -> RetrieveResponse:
            return RetrieveResponse(
                document_id=doc_id,
                index_id=idx_a,
                query="Q?",
                chunks=[sample_chunk(0, "Evidence.")],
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
        async def generate_structured[T: BaseModel](self, **_kwargs: Any) -> LLMResult[T]:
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
        session_factory=make_recording_session_factory(saved_runs),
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

    frames = parse_sse_frames(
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
    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []

    class _SimpleRetrieval:
        async def retrieve(self, *_args: Any, **_kwargs: Any) -> RetrieveResponse:
            return RetrieveResponse(
                document_id=doc_id,
                index_id=idx_a,
                query="Q?",
                chunks=[sample_chunk(0, "Evidence.")],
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

        async def generate_structured[T: BaseModel](self, **_kwargs: Any) -> LLMResult[T]:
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
        session_factory=make_recording_session_factory(saved_runs),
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

    frames = parse_sse_frames(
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


async def test_arena_expect_abstention_tags_langfuse_and_persists_rubric() -> None:
    """ArenaService forwards expect_abstention to Langfuse trace, evaluator, and retry_side."""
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

    retrieval = FakeRetrievalService(
        {idx_a: sample_retrieval_response(doc_id, idx_a, "parent_child")}
    )
    provider = FakeStreamingProvider(
        {
            "gemini-3.5-flash-lite": ["I do not have Texas data [1]."],
            "openai/gpt-4.1-mini": ["Texas data is missing from the context [1]."],
        }
    )
    service = ArenaService(
        session_factory=make_recording_session_factory(saved_runs),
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
    parsed = parse_sse_frames("".join(raw_frames))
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
        for name, payload in parse_sse_frames("".join(retry_frames))
        if name == "eval_result"
    )
    assert retry_eval["rubric"] == "abstention"
    assert retry_eval["winner"] == "tie"
    assert "abstention_probe" in recorded_traces[1]["tags"]
    assert recorded_traces[1]["metadata"]["expect_abstention"] is True
