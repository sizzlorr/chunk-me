"""Unit tests for ArenaService parallel streaming, ablation dedup, error isolation, and spend."""

import asyncio
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.db.models import ArenaRun
from chunk_me.schemas.arena import ArenaRunRead, ArenaStreamRequest, SidePipelineConfig
from chunk_me.schemas.retrieval import RetrieveResponse
from chunk_me.services.arena import (
    ArenaService,
    build_grounded_rag_prompt,
    order_chunks_for_context,
)
from chunk_me.services.evaluator import ArenaEvaluator
from chunk_me.services.llm.base import LLMResult, LLMStreamEvent
from tests.unit.arena_fixtures import (
    FakeRetrievalService,
    FakeStreamingProvider,
    make_recording_session_factory,
    parse_sse_frames,
    sample_chunk,
    sample_retrieval_response,
)


async def test_arena_service_model_comparison_streams_and_persists() -> None:
    """model_comparison runs 1 shared retrieval, interleaves deltas, and persists ArenaRun."""
    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []

    retrieval = FakeRetrievalService({idx_a: sample_retrieval_response(doc_id, idx_a, "markdown")})
    gemini_stub = FakeStreamingProvider({"gemini-3.5-flash-lite": ["Gem ", "answer [1]."]})
    openrouter_stub = FakeStreamingProvider({"openai/gpt-4.1-mini": ["GPT ", "reply [1]."]})

    service = ArenaService(
        session_factory=make_recording_session_factory(saved_runs),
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
    parsed = parse_sse_frames("".join(raw_frames))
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

    retrieval = FakeRetrievalService(
        {
            idx_a: sample_retrieval_response(doc_id, idx_a, "markdown"),
            idx_b: sample_retrieval_response(doc_id, idx_b, "recursive"),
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
        session_factory=make_recording_session_factory(saved_runs),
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
    parsed = parse_sse_frames("".join(raw_frames))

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


async def test_arena_ablation_mode_dedup_prompt_ordering_and_retry_config() -> None:
    """mode='ablation' deduplicates shared retrieval, isolates diffs, and tracks finish_reason."""
    doc_id = uuid4()
    idx_a = uuid4()

    chunks_5 = [
        sample_chunk(idx, f"Chunk {idx}").model_copy(update={"page_number": 5 - idx})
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
            return sample_retrieval_response(doc_id, index_id, "recursive")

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
        session_factory=make_recording_session_factory(saved_runs),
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

    frames_shared = parse_sse_frames(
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
    frames_dual = parse_sse_frames(
        "".join([f async for f in service.stream_run(req_dual, session_id="s-abl")])
    )
    assert sorted(retrieval.modes) == ["dense_only", "hybrid_rrf"]
    assert [p["side"] for n, p in frames_dual if n == "retrieval"] == ["a", "b"]


async def test_arena_service_flags_empty_length_limited_stream_and_preserves_tokens() -> None:
    """Empty stream ending with finish_reason='length' emits error SSE while preserving usage."""
    doc_id = uuid4()
    idx_a = uuid4()
    idx_b = uuid4()
    saved_runs: list[ArenaRun] = []

    retrieval = FakeRetrievalService(
        {
            idx_a: sample_retrieval_response(doc_id, idx_a, "markdown"),
            idx_b: sample_retrieval_response(doc_id, idx_b, "recursive"),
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
        session_factory=make_recording_session_factory(saved_runs),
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
    parsed = parse_sse_frames("".join(raw_frames))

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
            return sample_retrieval_response(doc_id, idx_a, "recursive")

    budget = _TrackingBudget()
    service = ArenaService(
        session_factory=make_recording_session_factory(saved_runs),
        retrieval_service=_SimpleRetrieval(),  # type: ignore[arg-type]
        providers={"gemini": _WorkingProvider(), "openrouter": _FailingProvider()},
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
    frames = parse_sse_frames(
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
            return sample_retrieval_response(doc_id, idx_a, "recursive")

    service = ArenaService(
        session_factory=make_recording_session_factory(saved_runs),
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
