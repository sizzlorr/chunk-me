"""Unit tests for live eval streaming, judge fallback logging, run_eval=False, and abstention."""

from uuid import uuid4

from chunk_me.db.models import ArenaRun
from chunk_me.schemas.arena import ArenaRetrySideRequest, ArenaStreamRequest
from chunk_me.services.arena import ArenaService
from chunk_me.services.evaluator import ArenaEvaluator
from chunk_me.services.llm.base import LLMProviderError
from tests.unit.arena_fixtures import (
    FakeRetrievalService,
    FakeStreamingProvider,
    SpyObservability,
    make_recording_session_factory,
    parse_sse_frames,
    sample_retrieval_response,
)
from tests.unit.evaluator_fixtures import StubJudgeProvider, judge_payload


async def test_arena_service_streams_live_eval_result_and_persists_trace_scores() -> None:
    """ArenaService emits streams_done -> eval_result -> done and logs trace scores."""
    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []
    obs = SpyObservability()
    judge = StubJudgeProvider(
        payload_by_side={
            "a": judge_payload(faithfulness=0.95, answer_relevancy=0.90, notes="Accurate."),
            "b": judge_payload(faithfulness=0.85, answer_relevancy=0.88, notes="Accurate."),
        }
    )
    provider = FakeStreamingProvider(default_script=["Grounded answer [1]."], input_tokens=50)
    service = ArenaService(
        session_factory=make_recording_session_factory(saved_runs),
        retrieval_service=FakeRetrievalService(
            default_response=sample_retrieval_response(doc_id, idx_a, "semantic")
        ),  # type: ignore[arg-type]
        providers={"gemini": provider, "openrouter": provider},
        evaluator=ArenaEvaluator(llm_provider=judge),
        observability=obs,
    )
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="Explain RRF",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
    )

    parsed = parse_sse_frames(
        "".join([frame async for frame in service.stream_run(req, session_id="sess-eval")])
    )
    event_names = [name for name, _ in parsed]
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

    trace = obs.traces[0]
    assert saved_runs[0].langfuse_trace_id == trace.trace_id
    all_obs_names = {s.name for s in trace.spans} | {g.name for g in trace.generations}
    assert all_obs_names == {"retrieval_shared", "generation_a", "generation_b", "llm_judge"}
    assert any(s["name"] == "winner" and s["value"] == "a" for s in trace.scores)


async def test_arena_logs_judge_fallback_reason_warning_and_status_message() -> None:
    """When LLM Judge falls back, Arena emits fallback_reason in SSE and logs Langfuse warning."""
    doc_id = uuid4()
    idx_a = uuid4()
    obs = SpyObservability()
    service = ArenaService(
        session_factory=make_recording_session_factory([]),
        retrieval_service=FakeRetrievalService(
            default_response=sample_retrieval_response(doc_id, idx_a, "recursive")
        ),  # type: ignore[arg-type]
        providers={"gemini": FakeStreamingProvider(default_script=["Answer [1]."])},
        evaluator=ArenaEvaluator(
            providers={
                "openrouter": StubJudgeProvider(
                    error=LLMProviderError("OpenRouter 404: No endpoints found for deepseek")
                )
            },
            judge_model="deepseek/deepseek-v4.1-flash",
        ),
        observability=obs,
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

    judge_obs = next(g for g in obs.traces[0].generations if g.name == "llm_judge")
    assert judge_obs.level == "WARNING"
    assert judge_obs.status_message == eval_payload["fallback_reason"]
    assert judge_obs.metadata["fallback_reason"] == eval_payload["fallback_reason"]
    assert judge_obs.output["fallback_reason"] == eval_payload["fallback_reason"]


async def test_arena_run_eval_false_skips_judge_and_langfuse_span() -> None:
    """When run_eval=False, ArenaService skips ArenaEvaluator, eval_result SSE, and llm_judge."""
    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []
    obs = SpyObservability()
    judge_stub = StubJudgeProvider(error=AssertionError("Judge must not be called"))
    service = ArenaService(
        session_factory=make_recording_session_factory(saved_runs),
        retrieval_service=FakeRetrievalService(
            default_response=sample_retrieval_response(doc_id, idx_a, "recursive")
        ),  # type: ignore[arg-type]
        providers={"gemini": FakeStreamingProvider(default_script=["Fast answer [1]."])},
        evaluator=ArenaEvaluator(llm_provider=judge_stub),
        observability=obs,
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
    all_obs_names = {s.name for s in obs.traces[0].spans} | {
        g.name for g in obs.traces[0].generations
    }
    assert "llm_judge" not in all_obs_names
    assert judge_stub.calls == 0
    assert saved_runs[0].eval_result is None


async def test_arena_expect_abstention_tags_langfuse_and_persists_rubric() -> None:
    """ArenaService forwards expect_abstention to Langfuse trace, evaluator, and retry_side."""
    doc_id = uuid4()
    idx_a = uuid4()
    saved_runs: list[ArenaRun] = []
    obs = SpyObservability()
    judge = StubJudgeProvider(
        payload_by_side={
            "a": judge_payload(
                abstention="full", answer_relevancy=0.1, notes="Honestly abstained."
            ),
            "b": judge_payload(
                abstention="partial", answer_relevancy=0.45, notes="Honestly abstained."
            ),
        }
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
        evaluator=ArenaEvaluator(llm_provider=judge),
        observability=obs,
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
    parsed = parse_sse_frames(
        "".join([frame async for frame in service.stream_run(req, session_id="sess-abst")])
    )
    eval_payload = next(payload for name, payload in parsed if name == "eval_result")
    assert eval_payload["rubric"] == "abstention"
    assert eval_payload["winner"] == "tie"
    assert eval_payload["side_a"]["abstained"] is True
    assert eval_payload["side_b"]["abstained"] is True
    assert eval_payload["side_a"]["answer_relevancy"] == 1.0
    assert eval_payload["side_b"]["answer_relevancy"] == 1.0
    assert all("ABSTENTION PROBE" in sp for sp in judge.system_prompts)
    assert "abstention_probe" in obs.traces[0].tags
    assert obs.traces[0].metadata["expect_abstention"] is True
    assert obs.traces[0].input_data["expect_abstention"] is True

    # Retry side preserves expect_abstention from stored eval_result.rubric == "abstention".
    stored_run = saved_runs[0]
    retry_service = ArenaService(
        session_factory=make_recording_session_factory(existing_run=stored_run),
        retrieval_service=retrieval,  # type: ignore[arg-type]
        providers={"gemini": provider, "openrouter": provider},
        evaluator=ArenaEvaluator(llm_provider=judge),
        observability=obs,
    )
    retry_frames = parse_sse_frames(
        "".join(
            [
                frame
                async for frame in retry_service.stream_retry_side(
                    run_id=stored_run.id,
                    request=ArenaRetrySideRequest(side="b"),
                    session_id="sess-abst",
                )
            ]
        )
    )
    retry_eval = next(payload for name, payload in retry_frames if name == "eval_result")
    assert retry_eval["rubric"] == "abstention"
    assert retry_eval["winner"] == "tie"
    assert "abstention_probe" in obs.traces[1].tags
    assert obs.traces[1].metadata["expect_abstention"] is True
