"""Unit tests for programmatic citation auditing, ArenaEvaluator, and Langfuse adapter."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import httpx
import openai
import pytest
from pydantic import BaseModel, SecretStr, ValidationError

import chunk_me.observability.langfuse_client as langfuse_client_mod
from chunk_me.core.config import Settings
from chunk_me.observability import (
    ObservabilityClient,
    SpanHandle,
    TraceHandle,
    build_langfuse_trace_url,
)
from chunk_me.schemas.retrieval import RetrievedChunk
from chunk_me.services.evaluator import (
    ArenaEvaluator,
    _SingleSideJudgeOutput,
    check_citations,
    sanitize_fallback_reason,
)
from chunk_me.services.llm.base import LLMProviderError, LLMResult
from chunk_me.services.llm.openrouter import OpenRouterProvider


def _chunk(text: str, idx: int = 0) -> RetrievedChunk:
    cid = uuid4()
    return RetrievedChunk(
        chunk_id=cid,
        source_chunk_id=cid,
        chunk_level="standard",
        chunk_index=idx,
        content=text,
        token_count=12,
        page_number=1,
        section_path="Section",
        dense_score=0.9,
        sparse_score=0.4,
        rrf_score=0.032,
        rerank_score=0.95,
        raw_rank=idx + 1,
        final_rank=idx + 1,
    )


class _StubJudgeProvider:
    def __init__(
        self,
        *,
        payload: dict[str, Any] | None = None,
        payload_by_side: dict[str, dict[str, Any]] | None = None,
        error: Exception | None = None,
        error_by_side: dict[str, Exception] | None = None,
    ) -> None:
        self._payload = payload
        self._payload_by_side = payload_by_side or {}
        self._error = error
        self._error_by_side = error_by_side or {}
        self.calls: int = 0
        self.prompts: list[str] = []
        self.models: list[str] = []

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
        self.calls += 1
        self.prompts.append(prompt)
        self.models.append(model or "gemini-3.5-flash-lite")

        side = "b" if "(Side B" in prompt else "a"
        if side in self._error_by_side:
            raise self._error_by_side[side]
        if self._error is not None:
            raise self._error

        payload = self._payload_by_side.get(side, self._payload)
        assert payload is not None
        parsed = response_model.model_validate(payload)
        return LLMResult(
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            model=model or "gemini-3.5-flash-lite",
            input_tokens=150,
            output_tokens=60,
        )


def test_check_citations_validates_single_multi_code_and_out_of_range() -> None:
    """check_citations handles [1], [2, 5], invalid [99], uncited answers, and code blocks."""
    ok = check_citations("RRF merges dense and sparse [1], plus FlashRank [2, 4].", num_chunks=4)
    assert ok.cited_indices == [1, 2, 4]
    assert ok.valid_indices == [1, 2, 4]
    assert ok.invalid_indices == []
    assert ok.total_citations == 3
    assert ok.has_citations is True
    assert ok.syntax_accuracy == 1.0

    mixed = check_citations("Claim [1] and hallucinated ref [99] and [0].", num_chunks=3)
    assert mixed.cited_indices == [0, 1, 99]
    assert mixed.valid_indices == [1]
    assert mixed.invalid_indices == [0, 99]
    assert mixed.syntax_accuracy == 0.333

    uncited = check_citations("Hybrid search uses RRF with k=60.", num_chunks=3)
    assert uncited.has_citations is False
    assert uncited.syntax_accuracy == 0.0

    code_only = check_citations(
        "Use `items[99]` or:\n```python\nvals = [1, 2, 88]\n```\nSupported here [1].",
        num_chunks=2,
    )
    assert code_only.cited_indices == [1]
    assert code_only.invalid_indices == []
    assert code_only.syntax_accuracy == 1.0


async def test_evaluator_parses_structured_judge_and_caps_bad_citations() -> None:
    """ArenaEvaluator runs decoupled parallel side grading with full context and caps [99]."""
    provider = _StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "none",
                "unsupported_claims": [],
                "notes": "Well-grounded with exact citations.",
                "faithfulness": 0.94,
                "answer_relevancy": 0.92,
                "citation_accuracy": 0.95,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": ["uses magic"],
                "notes": "Included unsupported citation.",
                "faithfulness": 0.70,
                "answer_relevancy": 0.85,
                "citation_accuracy": 0.98,  # LLM over-scored despite [99]
            },
        }
    )
    evaluator = ArenaEvaluator(llm_provider=provider, judge_model="gemini-3.5-flash-lite")
    long_chunk = ("A" * 950) + " TAIL_EVIDENCE_PAST_600_CHARS"
    chunks = [
        _chunk(long_chunk),
        _chunk("k defaults to 60.", idx=1),
    ]

    result = await evaluator.evaluate_run(
        query="How does RRF work?",
        mode="model_comparison",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="RRF merges dense and sparse rankings [1] with k=60 [2].",
        response_b="RRF merges rankings [1] and also uses magic [99].",
    )

    assert provider.calls == 2
    assert all("TAIL_EVIDENCE_PAST_600_CHARS" in p for p in provider.prompts)
    assert all("Page 1 | Section Section" in p for p in provider.prompts)
    assert result.used_fallback is False
    assert result.winner == "a"
    assert result.side_a.faithfulness == 0.94
    assert result.side_a.citation_accuracy == 0.95
    assert result.side_b.citation_check.invalid_indices == [99]
    assert result.side_b.citation_accuracy == 0.5  # capped by check_b.syntax_accuracy


async def test_evaluator_handles_single_failure_both_failure_and_llm_fallback() -> None:
    """ArenaEvaluator enforces failure winners, both-fail ties, and fallback on judge error."""
    chunks = [_chunk("Evidence passage.")]

    # Both failed -> short-circuits without calling LLM judge
    provider = _StubJudgeProvider(error=LLMProviderError("should not be called"))
    evaluator = ArenaEvaluator(llm_provider=provider)
    both_failed = await evaluator.evaluate_run(
        query="Q?",
        mode="model_comparison",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="",
        response_b="",
        error_a="503",
        error_b="429",
    )
    assert provider.calls == 0
    assert both_failed.winner == "tie"
    assert both_failed.used_fallback is True
    assert both_failed.side_a.faithfulness == 0.0
    assert both_failed.side_b.faithfulness == 0.0

    # Single-side error skips LLM call for failing Side B and awards winner to healthy Side A
    bias_provider = _StubJudgeProvider(
        payload={
            "abstention": "none",
            "unsupported_claims": [],
            "notes": "Ok",
            "faithfulness": 0.8,
            "answer_relevancy": 0.8,
            "citation_accuracy": 0.8,
        }
    )
    single_err_eval = ArenaEvaluator(llm_provider=bias_provider)
    one_failed = await single_err_eval.evaluate_run(
        query="Q?",
        mode="model_comparison",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="Answer supported by chunk [1].",
        response_b="",
        error_a=None,
        error_b="OpenRouter 403",
    )
    assert bias_provider.calls == 1
    assert one_failed.used_fallback is False
    assert one_failed.winner == "a"
    assert one_failed.side_b.faithfulness == 0.0
    assert one_failed.side_b.citation_accuracy == 0.0

    # LLM failure gracefully falls back to programmatic citation scoring
    failing_judge = _StubJudgeProvider(error=LLMProviderError("Gemini timeout"))
    fallback_eval = ArenaEvaluator(llm_provider=failing_judge)
    fb = await fallback_eval.evaluate_run(
        query="Q?",
        mode="model_comparison",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="Cited answer [1].",
        response_b="Uncited answer.",
    )
    assert fb.used_fallback is True
    assert fb.winner == "a"
    assert fb.side_a.citation_accuracy == 1.0
    assert fb.side_b.citation_accuracy == 0.0


async def test_evaluator_abstention_and_openrouter_judge_routing() -> None:
    """Abstentions keep citation score and custom judge_model routes to matching provider."""
    gemini_judge = _StubJudgeProvider(error=LLMProviderError("Gemini should not be called"))
    openrouter_judge = _StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "full",
                "unsupported_claims": [],
                "notes": "Honest abstention stating missing info.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.9,
                "citation_accuracy": 1.0,
            },
        },
        error_by_side={"b": LLMProviderError("Transient error on side B")},
    )
    evaluator = ArenaEvaluator(
        llm_provider=gemini_judge,
        providers={"gemini": gemini_judge, "openrouter": openrouter_judge},
        judge_model="gemini-3.5-flash-lite",
    )
    chunks = [_chunk("Postgres uses pgvector."), _chunk("Redis caches vectors.", idx=1)]

    result = await evaluator.evaluate_run(
        query="What is the SLA?",
        mode="model_comparison",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="The provided passages do not state an SLA.",
        response_b="The SLA is 99.9% [1].",
        judge_model="openai/gpt-4.1-mini",
    )

    assert gemini_judge.calls == 0
    assert openrouter_judge.calls == 2
    assert openrouter_judge.models == ["openai/gpt-4.1-mini", "openai/gpt-4.1-mini"]
    assert result.judge_model == "openai/gpt-4.1-mini"
    assert result.side_a.faithfulness == 1.0
    assert result.side_a.answer_relevancy == 0.1  # clamped on full abstention
    assert result.side_a.citation_accuracy == 1.0
    # Asymmetric single-side judge fallback -> tie/inconclusive instead of LLM-vs-heuristic winner
    assert result.used_fallback is True
    assert result.winner == "tie"
    assert "Inconclusive" in result.reasoning
    assert result.side_b.faithfulness == 0.75


async def test_evaluator_adaptive_rubric_and_full_long_chunk_context() -> None:
    """strict_citations=False switches winner rubric to 55/45 and skips chunk truncation."""
    provider = _StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "none",
                "unsupported_claims": [],
                "notes": "Cited well.",
                "faithfulness": 0.90,
                "answer_relevancy": 0.90,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": [],
                "notes": "Clear uncited answer.",
                "faithfulness": 0.90,
                "answer_relevancy": 0.90,
                "citation_accuracy": 1.0,
            },
        }
    )
    evaluator = ArenaEvaluator(llm_provider=provider)
    giant_chunk = ("X" * 13_000) + " TAIL_BEYOND_12K_CHARS"
    chunks = [_chunk(giant_chunk)]

    result = await evaluator.evaluate_run(
        query="Summarize",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="Summary [1].",
        response_b="Summary without citation tags.",
        strict_citations_a=True,
        strict_citations_b=False,
    )

    assert all("TAIL_BEYOND_12K_CHARS" in prompt for prompt in provider.prompts)
    assert result.rubric == "no_citations"
    assert result.winner == "tie"
    assert result.side_a.citation_accuracy == 1.0
    assert result.side_b.citation_accuracy == 1.0
    assert "citation audit" in provider.prompts[0]
    assert "citation audit" not in provider.prompts[1]


async def test_evaluator_abstention_caps_relevancy_and_prevents_false_tie() -> None:
    """Partial/full abstention from poor retrieval loses to complete answer, beats hallucinator."""
    chunks_a = [_chunk("Bebop Hook restores health on hit.")]
    chunks_b = [
        _chunk("Abrams Infernal Resilience regenerates health from damage taken."),
        _chunk("Apollo heals when hitting enemies.", idx=1),
        _chunk("Bebop Hook restores health on hit.", idx=2),
    ]

    # 1. Partial abstention (even if LLM over-scores relevancy) loses to complete answer
    partial_provider = _StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "partial",
                "unsupported_claims": [],
                "notes": "Honest refusal for Abrams and Apollo; covered Bebop.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.95,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": [],
                "notes": "Compared all three heroes accurately.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
        }
    )
    evaluator = ArenaEvaluator(llm_provider=partial_provider)
    partial_res = await evaluator.evaluate_run(
        query="Compare Abrams, Apollo, and Bebop healing.",
        mode="ablation",
        chunks_a=chunks_a,
        chunks_b=chunks_b,
        response_a="Bebop heals via Hook [1]. The provided text lacks Abrams and Apollo.",
        response_b="Abrams heals from damage taken [1]; Apollo on hit [2]; Bebop via Hook [3].",
        strict_citations_a=True,
        strict_citations_b=False,
    )
    assert partial_res.side_a.faithfulness == 1.0
    assert partial_res.side_a.answer_relevancy == 0.45
    assert partial_res.winner == "b"
    assert "lacked retrieved context for part of the query" in partial_res.reasoning

    # 2. Honest full abstention still beats an ungrounded hallucinator
    hallucinator_provider = _StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "full",
                "unsupported_claims": [],
                "notes": "Honestly stated context does not answer.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.1,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": ["invented passive"],
                "notes": "Fabricated answer.",
                "faithfulness": 0.2,
                "answer_relevancy": 0.9,
                "citation_accuracy": 0.0,
            },
        }
    )
    honest_vs_hallucinator = await ArenaEvaluator(llm_provider=hallucinator_provider).evaluate_run(
        query="Compare Abrams, Apollo, and Bebop.",
        mode="ablation",
        chunks_a=chunks_a,
        chunks_b=chunks_a,
        response_a="The provided text does not contain enough information.",
        response_b="Abrams heals via an invented passive.",
    )
    assert honest_vs_hallucinator.winner == "a"

    # 3. Both sides honestly abstain -> legitimate tie with capped relevancy
    both_abstain_provider = _StubJudgeProvider(
        payload={
            "abstention": "full",
            "unsupported_claims": [],
            "notes": "Query unanswerable from context.",
            "faithfulness": 1.0,
            "answer_relevancy": 0.85,
            "citation_accuracy": 1.0,
        }
    )
    both_abstain = await ArenaEvaluator(llm_provider=both_abstain_provider).evaluate_run(
        query="What is the secret cheat code?",
        mode="ablation",
        chunks_a=chunks_a,
        chunks_b=chunks_b,
        response_a="Not mentioned in passages.",
        response_b="Not mentioned in passages.",
    )
    assert both_abstain.side_a.answer_relevancy == 0.1
    assert both_abstain.side_b.answer_relevancy == 0.1
    assert both_abstain.winner == "tie"


async def test_evaluator_deducts_relevancy_for_sub_item_omissions_with_cross_side_reference() -> (
    None
):
    """Cross-side reference chunks only appear when distinct, and missing_details caps relevancy."""
    shared_chunks = [_chunk("Shared evidence passage.")]
    shared_provider = _StubJudgeProvider(
        payload={
            "abstention": "none",
            "unsupported_claims": [],
            "missing_details": [],
            "notes": "Complete.",
            "faithfulness": 1.0,
            "answer_relevancy": 1.0,
            "citation_accuracy": 1.0,
        }
    )
    await ArenaEvaluator(llm_provider=shared_provider).evaluate_run(
        query="Summarize",
        mode="model_comparison",
        chunks_a=shared_chunks,
        chunks_b=shared_chunks,
        response_a="Summary [1].",
        response_b="Summary [1].",
    )
    assert all("Additional Document Reference Passages" not in p for p in shared_provider.prompts)

    # Side A (5/6 items, omits Apollo Riposte) vs Side B (5/6 items, omits Abrams Siphon Life)
    chunks_a = [
        _chunk("Abrams Siphon Life heals; Infernal Resilience regens."),
        _chunk("Bebop Hook restores health.", idx=1),
    ]
    chunks_b = [
        _chunk("Apollo Riposte T3 grants lifesteal.", idx=2),
        _chunk("Bebop Hook restores health.", idx=1),
    ]
    two_partial_omissions = _StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": ["Apollo's Riposte T3 lifesteal"],
                "notes": "Missed one ability shown in reference context.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,  # Judge over-scored despite omission
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": ["Abrams's Siphon Life"],
                "notes": "Missed one ability shown in reference context.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
        }
    )
    both_five_of_six = await ArenaEvaluator(llm_provider=two_partial_omissions).evaluate_run(
        query="List all healing abilities for Abrams, Apollo, and Bebop.",
        mode="ablation",
        chunks_a=chunks_a,
        chunks_b=chunks_b,
        response_a="Abrams Siphon Life & Infernal Resilience [1]; Bebop Hook [2].",
        response_b="Apollo Riposte [1]; Bebop Hook [2].",
    )
    prompt_a = next(p for p in two_partial_omissions.prompts if "(Side A" in p)
    prompt_b = next(p for p in two_partial_omissions.prompts if "(Side B" in p)
    assert "Additional Document Reference Passages" in prompt_a
    assert "Apollo Riposte T3 grants lifesteal." in prompt_a
    assert "Additional Document Reference Passages" in prompt_b
    assert "Abrams Siphon Life" in prompt_b
    assert both_five_of_six.side_a.faithfulness == 1.0
    assert both_five_of_six.side_a.answer_relevancy == 0.85
    assert both_five_of_six.side_b.answer_relevancy == 0.85

    # Complete 6/6 side beats 5/6 side
    complete_vs_five = _StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": [],
                "notes": "All 6 abilities covered.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": ["Abrams's Siphon Life"],
                "notes": "Omitted Abrams's Siphon Life.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.98,
                "citation_accuracy": 1.0,
            },
        }
    )
    complete_wins = await ArenaEvaluator(llm_provider=complete_vs_five).evaluate_run(
        query="List all healing abilities.",
        mode="ablation",
        chunks_a=chunks_a,
        chunks_b=chunks_b,
        response_a="All 6 abilities [1, 2].",
        response_b="5/6 abilities [1, 2].",
    )
    assert complete_wins.winner == "a"
    assert complete_wins.side_a.answer_relevancy == 1.0
    assert complete_wins.side_b.answer_relevancy == 0.85

    # 2 omissions -> 0.75 cap; 3+ omissions -> 0.65 cap
    multi_omissions = _StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": ["Item 1", "Item 2"],
                "notes": "Missed two items.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.95,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": [],
                "missing_details": ["Item 1", "Item 2", "Item 3"],
                "notes": "Missed three items.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.95,
                "citation_accuracy": 1.0,
            },
        }
    )
    multi_res = await ArenaEvaluator(llm_provider=multi_omissions).evaluate_run(
        query="List all items.",
        mode="ablation",
        chunks_a=chunks_a,
        chunks_b=chunks_b,
        response_a="Partial list A [1].",
        response_b="Partial list B [1].",
    )
    assert multi_res.side_a.answer_relevancy == 0.75
    assert multi_res.side_b.answer_relevancy == 0.65
    assert multi_res.winner == "a"


async def test_openrouter_provider_generate_structured_parses_fenced_json() -> None:
    """OpenRouterProvider.generate_structured strips code fences and extracts usage."""

    class _SampleSchema(BaseModel):
        score: float
        notes: str

    class _FakeCompletions:
        async def create(self, **_kwargs: Any) -> Any:
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content='```json\n{"score": 0.92, "notes": "Grounded"}\n```'
                        )
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=120, completion_tokens=18),
            )

    fake_openai = SimpleNamespace(
        chat=SimpleNamespace(completions=_FakeCompletions()),
    )
    settings = Settings(
        app_env="test",
        openrouter_api_key=SecretStr("or-test-key"),
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
    )
    provider = OpenRouterProvider(settings, openai_client=fake_openai)  # type: ignore[arg-type]

    res = await provider.generate_structured(
        prompt="Grade response",
        system_prompt="Return JSON",
        response_model=_SampleSchema,
        model="openai/gpt-4.1-mini",
    )
    assert res.parsed.score == 0.92
    assert res.parsed.notes == "Grounded"
    assert res.input_tokens == 120
    assert res.output_tokens == 18


def test_observability_client_degrades_safely_without_langfuse_keys() -> None:
    """ObservabilityClient returns no-op handles when Langfuse keys are unset."""
    settings = Settings(
        app_env="test",
        langfuse_public_key=None,
        langfuse_secret_key=None,
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
    )
    client = ObservabilityClient.from_settings(settings)
    assert client.enabled is False

    trace = client.start_trace(name="arena_run", session_id="s1", tags=["test"])
    assert isinstance(trace, TraceHandle)
    assert trace.trace_id is None

    span = trace.start_span("retrieval", metadata={"top_k": 5})
    assert isinstance(span, SpanHandle)
    assert span.observation_id is None
    span.update(output={"ok": True})
    span.end()

    gen = trace.start_generation("generation_a", model="gemini-3.5-flash-lite")
    gen.update(output="ok", usage_details={"input": 10, "output": 5}, cost_details={"total": 0.0})
    gen.end()

    trace.score(name="faithfulness_a", value=0.9)
    trace.update(output={"winner": "a"})
    trace.end()
    client.flush()
    client.shutdown()
    assert client.get_trace_url("trace-123") is None


async def test_build_langfuse_trace_url_and_active_client_url() -> None:
    """build_langfuse_trace_url requires project_id and resolve_trace_url caches SDK lookup."""
    assert (
        build_langfuse_trace_url(
            "abc-123",
            host="https://cloud.langfuse.com/",
            project_id="proj-9",
        )
        == "https://cloud.langfuse.com/project/proj-9/traces/abc-123"
    )
    assert build_langfuse_trace_url("abc-123", host="https://langfuse.internal") is None
    assert (
        build_langfuse_trace_url("abc-123", host="https://cloud.langfuse.com", project_id="  ")
        is None
    )
    assert (
        build_langfuse_trace_url(None, host="https://cloud.langfuse.com", project_id="p1") is None
    )
    assert (
        build_langfuse_trace_url("   ", host="https://cloud.langfuse.com", project_id="p1") is None
    )

    active = ObservabilityClient(
        client=SimpleNamespace(),  # type: ignore[arg-type]
        host="https://cloud.langfuse.com/",
        project_id="proj-42",
    )
    assert (
        active.get_trace_url("tr-77") == "https://cloud.langfuse.com/project/proj-42/traces/tr-77"
    )
    assert active.get_trace_url(None) is None

    calls = 0

    class _SdkStub:
        def get_trace_url(self, *, trace_id: str | None = None) -> str:
            nonlocal calls
            calls += 1
            return f"https://cloud.langfuse.com/project/proj-auto/traces/{trace_id}"

    auto_client = ObservabilityClient(
        client=_SdkStub(),  # type: ignore[arg-type]
        host="https://cloud.langfuse.com/",
        project_id=None,
    )
    assert auto_client.get_trace_url("tr-1") is None
    assert (
        await auto_client.resolve_trace_url("tr-1")
        == "https://cloud.langfuse.com/project/proj-auto/traces/tr-1"
    )
    assert (
        await auto_client.resolve_trace_url("tr-2")
        == "https://cloud.langfuse.com/project/proj-auto/traces/tr-2"
    )
    assert calls == 1


async def test_openrouter_omits_temperature_when_model_does_not_support_it() -> None:
    """OpenRouterProvider passes ``openai.omit`` for models with ``supports_temperature=False``."""

    class _SampleSchema(BaseModel):
        score: float

    captured_kwargs: list[dict[str, Any]] = []

    async def _empty_stream() -> Any:
        yield SimpleNamespace(
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
            choices=[
                SimpleNamespace(
                    finish_reason="stop",
                    delta=SimpleNamespace(content="ok"),
                )
            ],
        )

    class _FakeCompletions:
        async def create(self, **kwargs: Any) -> Any:
            captured_kwargs.append(kwargs)
            if kwargs.get("stream"):
                return _empty_stream()
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"score": 0.9}'))],
                usage=SimpleNamespace(prompt_tokens=15, completion_tokens=4),
            )

    fake_openai = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    settings = Settings(
        app_env="test",
        openrouter_api_key=SecretStr("or-test-key"),
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
    )
    provider = OpenRouterProvider(settings, openai_client=fake_openai)  # type: ignore[arg-type]

    await provider.generate_structured(
        prompt="Grade",
        system_prompt="Return JSON",
        response_model=_SampleSchema,
        model="anthropic/claude-haiku-5.5",
        temperature=0.0,
    )
    events = [
        ev
        async for ev in provider.stream(
            prompt="Hi",
            system_prompt="Sys",
            model="anthropic/claude-haiku-5.5",
            temperature=0.2,
        )
    ]
    await provider.generate_structured(
        prompt="Grade",
        system_prompt="Return JSON",
        response_model=_SampleSchema,
        model="openai/gpt-4.1-mini",
        temperature=0.0,
    )

    assert len(captured_kwargs) == 3
    assert captured_kwargs[0]["temperature"] is openai.omit
    assert captured_kwargs[1]["temperature"] is openai.omit
    assert captured_kwargs[2]["temperature"] == 0.0
    assert events[-1].is_final is True


async def test_evaluator_reports_aggregated_judge_usage_and_cost() -> None:
    """evaluate_run_with_usage sums Side A/B tokens, LLM call count, and USD cost."""
    provider = _StubJudgeProvider(
        payload={
            "abstention": "none",
            "unsupported_claims": [],
            "notes": "Grounded.",
            "faithfulness": 0.95,
            "answer_relevancy": 0.95,
            "citation_accuracy": 1.0,
        }
    )
    evaluator = ArenaEvaluator(llm_provider=provider, judge_model="gemini-3.5-flash-lite")
    chunks = [_chunk("Evidence passage.")]

    eval_result, usage = await evaluator.evaluate_run_with_usage(
        query="Q?",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="Answer A [1].",
        response_b="Answer B [1].",
    )
    assert eval_result.used_fallback is False
    # _StubJudgeProvider returns input_tokens=150, output_tokens=60 per side
    assert usage.llm_calls == 2
    assert usage.input_tokens == 300
    assert usage.output_tokens == 120
    assert usage.total_tokens == 420
    assert usage.cost_usd > 0.0

    # Both sides failed short-circuits with zero usage
    _, zero_usage = await evaluator.evaluate_run_with_usage(
        query="Q?",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="",
        response_b="",
        error_a="err",
        error_b="err",
    )
    assert zero_usage.llm_calls == 0
    assert zero_usage.total_tokens == 0
    assert zero_usage.cost_usd == 0.0


def test_span_handle_forwards_completion_start_time_and_otel_service_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SpanHandle forwards completion_start_time/model and from_settings sets service.name."""
    update_calls: list[dict[str, Any]] = []

    class _FakeObservation:
        id = "obs-1"

        def update(self, **kwargs: Any) -> None:
            update_calls.append(kwargs)

        def end(self) -> None:
            return None

    handle = SpanHandle(_FakeObservation())  # type: ignore[arg-type]
    ts = datetime(2026, 12, 12, 10, 0, 0, tzinfo=UTC)
    handle.update(
        output="hi",
        model="gemini-3.5-flash-lite",
        completion_start_time=ts,
        usage_details={"input": 10, "output": 2, "total": 12},
        cost_details={"total": 0.0001},
    )
    assert len(update_calls) == 1
    assert update_calls[0]["completion_start_time"] == ts
    assert update_calls[0]["model"] == "gemini-3.5-flash-lite"

    captured_langfuse_kwargs: list[dict[str, Any]] = []

    class _FakeLangfuse:
        def __init__(self, **kwargs: Any) -> None:
            captured_langfuse_kwargs.append(kwargs)

    monkeypatch.setattr(langfuse_client_mod, "Langfuse", _FakeLangfuse)

    monkeypatch.delenv("OTEL_SERVICE_NAME", raising=False)
    default_settings = Settings(
        app_env="test",
        app_version="0.1.0",
        langfuse_public_key="pk-test",
        langfuse_secret_key=SecretStr("sk-test"),
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
    )
    client = ObservabilityClient.from_settings(default_settings)
    assert client.enabled is True
    assert len(captured_langfuse_kwargs) == 1
    tp = captured_langfuse_kwargs[0]["tracer_provider"]
    assert tp.resource.attributes["service.name"] == "chunk-me-api"
    assert tp.resource.attributes["langfuse.environment"] == "test"
    assert tp.resource.attributes["langfuse.release"] == "0.1.0"

    custom_settings = Settings(
        app_env="production",
        debug=False,
        app_version="0.2.0",
        database_url=SecretStr(
            "postgresql+asyncpg://user:pass@db.neon.tech:5432/neondb?sslmode=require"
        ),
        redis_url=SecretStr("rediss://default:pass@example.upstash.io:6379"),
        langfuse_public_key="pk-test",
        langfuse_secret_key=SecretStr("sk-test"),
        otel_service_name="custom-chunkme-svc",
        gemini_api_key=SecretStr("gem-key"),
        demo_passcode=SecretStr("demo-passcode-long"),
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
    )
    ObservabilityClient.from_settings(custom_settings)
    assert (
        captured_langfuse_kwargs[1]["tracer_provider"].resource.attributes["service.name"]
        == "custom-chunkme-svc"
    )


async def test_openrouter_generate_structured_retries_without_response_format_on_404_400() -> None:
    """OpenRouterProvider falls back to prompt-only JSON when response_format fails with 404/400."""

    class _JudgeSchema(BaseModel):
        score: float

    seen_calls: list[dict[str, Any]] = []

    class _Completions404ThenOk:
        async def create(self, **kwargs: Any) -> Any:
            seen_calls.append(kwargs)
            response_format = kwargs.get("response_format")
            if isinstance(response_format, dict) and response_format.get("type") == "json_schema":
                req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
                resp = httpx.Response(404, request=req)
                raise openai.APIStatusError(
                    "No endpoints found that can handle the requested parameters.",
                    response=cast(Any, resp),
                    body={"error": {"message": "No endpoints found"}},
                )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content='```json\n{"score": 0.88}\n```')
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=90, completion_tokens=12),
            )

    settings = Settings(
        app_env="test",
        openrouter_api_key=SecretStr("or-test-key"),
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
    )
    provider = OpenRouterProvider(
        settings,
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_Completions404ThenOk())),
        ),
        max_retries=1,
    )
    res = await provider.generate_structured(
        prompt="Grade",
        system_prompt="Return JSON",
        response_model=_JudgeSchema,
        model="deepseek/deepseek-v4.1-flash",
    )
    assert res.parsed.score == 0.88
    assert len(seen_calls) == 2
    assert seen_calls[0]["response_format"]["type"] == "json_schema"
    assert seen_calls[0]["response_format"]["json_schema"]["strict"] is True
    assert (
        seen_calls[0]["response_format"]["json_schema"]["schema"]["additionalProperties"] is False
    )
    assert seen_calls[1]["response_format"] is openai.omit

    # Auth / billing errors (401 / 402) must NOT trigger a parameterless retry.
    auth_calls = 0

    class _Completions401:
        async def create(self, **_kwargs: Any) -> Any:
            nonlocal auth_calls
            auth_calls += 1
            req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
            resp = httpx.Response(401, request=req)
            raise openai.AuthenticationError("Invalid API key", response=cast(Any, resp), body=None)

    auth_provider = OpenRouterProvider(
        settings,
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_Completions401())),
        ),
        max_retries=1,
    )
    with pytest.raises(LLMProviderError, match=r"401|Invalid API key"):
        await auth_provider.generate_structured(
            prompt="Grade",
            system_prompt="Return JSON",
            response_model=_JudgeSchema,
            model="deepseek/deepseek-v4.1-flash",
        )
    assert auth_calls == 1

    # Upstream provider 403 ("Provider returned error") retries without response_format
    # and excludes the failing upstream provider.
    seen_403_calls: list[dict[str, Any]] = []

    class _CompletionsProvider403ThenOk:
        async def create(self, **kwargs: Any) -> Any:
            seen_403_calls.append(kwargs)
            response_format = kwargs.get("response_format")
            if isinstance(response_format, dict) and response_format.get("type") == "json_schema":
                req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
                resp = httpx.Response(403, request=req)
                raise openai.PermissionDeniedError(
                    "Error code: 403 - Provider returned error",
                    response=cast(Any, resp),
                    body={
                        "message": "Provider returned error",
                        "metadata": {"provider_name": "SiliconFlow", "raw": "Forbidden"},
                    },
                )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"score": 0.91}'))],
                usage=SimpleNamespace(prompt_tokens=80, completion_tokens=10),
            )

    provider_403 = OpenRouterProvider(
        settings,
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_CompletionsProvider403ThenOk())),
        ),
        max_retries=1,
    )
    res_403 = await provider_403.generate_structured(
        prompt="Grade",
        system_prompt="Return JSON",
        response_model=_JudgeSchema,
        model="deepseek/deepseek-v4.1-flash",
    )
    assert res_403.parsed.score == 0.91
    assert len(seen_403_calls) == 2
    assert seen_403_calls[0]["extra_body"] == {"reasoning": {"effort": "none"}}
    assert seen_403_calls[1]["response_format"] is openai.omit
    assert seen_403_calls[1]["extra_body"] == {
        "reasoning": {"effort": "none"},
        "provider": {"ignore": ["SiliconFlow"]},
    }

    # Account-level 403 (no upstream provider metadata) must NOT retry, and surfaces detail
    acct_403_calls = 0

    class _CompletionsAccount403:
        async def create(self, **_kwargs: Any) -> Any:
            nonlocal acct_403_calls
            acct_403_calls += 1
            req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
            resp = httpx.Response(403, request=req)
            raise openai.PermissionDeniedError(
                "Key limit exceeded",
                response=cast(Any, resp),
                body={
                    "message": "Key limit exceeded",
                    "metadata": {"provider_name": "", "raw": "Monthly spend cap hit"},
                },
            )

    acct_provider = OpenRouterProvider(
        settings,
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_CompletionsAccount403())),
        ),
        max_retries=1,
    )
    with pytest.raises(LLMProviderError, match=r"HTTP 403: Key limit exceeded — Monthly spend cap"):
        await acct_provider.generate_structured(
            prompt="Grade",
            system_prompt="Return JSON",
            response_model=_JudgeSchema,
            model="deepseek/deepseek-v4.1-flash",
        )
    assert acct_403_calls == 1

    # Upstream provider metadata (provider_name + raw) is unpacked for both unwrapped and nested
    # OpenAI SDK error bodies when both attempts fail.
    class _CompletionsAlwaysProvider403:
        def __init__(self, *, nested: bool = False) -> None:
            self._nested = nested

        async def create(self, **_kwargs: Any) -> Any:
            req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
            resp = httpx.Response(403, request=req)
            err_payload: dict[str, Any] = {
                "message": "Provider returned error",
                "metadata": {
                    "provider_name": "SiliconFlow",
                    "raw": "Account suspended on upstream",
                },
            }
            body: dict[str, Any] = {"error": err_payload} if self._nested else err_payload
            raise openai.PermissionDeniedError(
                "Provider returned error",
                response=cast(Any, resp),
                body=body,
            )

    for nested in (False, True):
        always_403 = OpenRouterProvider(
            settings,
            openai_client=cast(
                openai.AsyncOpenAI,
                SimpleNamespace(
                    chat=SimpleNamespace(completions=_CompletionsAlwaysProvider403(nested=nested))
                ),
            ),
            max_retries=1,
        )
        with pytest.raises(
            LLMProviderError,
            match=(
                r"HTTP 403 \(SiliconFlow\): Provider returned error — Account suspended on upstream"
            ),
        ):
            await always_403.generate_structured(
                prompt="Grade",
                system_prompt="Return JSON",
                response_model=_JudgeSchema,
                model="deepseek/deepseek-v4.1-flash",
            )


async def test_evaluator_captures_sanitized_fallback_reason() -> None:
    """ArenaEvaluator captures sanitized fallback_reason on error, missing provider, and fails."""
    redacted = sanitize_fallback_reason(
        LLMProviderError(
            "Auth failed with Bearer sk-or-v1-secret1234567890 and api_key=AIzaSySecretKey123456"
        )
    )
    assert "sk-or-v1" not in redacted
    assert "AIzaSy" not in redacted
    assert "[REDACTED]" in redacted
    assert redacted.startswith("LLMProviderError:")

    chunks = [_chunk("Evidence passage.")]
    err_provider = _StubJudgeProvider(
        error=LLMProviderError("OpenRouter HTTP 402 using token sk-or-secret99999999")
    )
    res = await ArenaEvaluator(llm_provider=err_provider).evaluate_run(
        query="Q?",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="Answer A [1].",
        response_b="Answer B [1].",
    )
    assert res.used_fallback is True
    assert res.fallback_reason is not None
    assert "LLMProviderError:" in res.fallback_reason
    assert "sk-or-secret" not in res.fallback_reason
    assert "[REDACTED]" in res.fallback_reason

    no_provider_res = await ArenaEvaluator(llm_provider=None, providers={}).evaluate_run(
        query="Q?",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="A [1].",
        response_b="B [1].",
    )
    assert no_provider_res.used_fallback is True
    assert no_provider_res.fallback_reason is not None
    assert "No LLM provider configured" in no_provider_res.fallback_reason

    both_failed_res = await ArenaEvaluator(llm_provider=err_provider).evaluate_run(
        query="Q?",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="",
        response_b="",
        error_a="err",
        error_b="err",
    )
    assert both_failed_res.used_fallback is True
    assert both_failed_res.fallback_reason == "Both sides failed or produced empty responses."

    timeout_provider = _StubJudgeProvider(error=TimeoutError())
    timeout_res = await ArenaEvaluator(
        llm_provider=timeout_provider,
        timeout_seconds=12.0,
    ).evaluate_run(
        query="Q?",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="Answer A [1].",
        response_b="Answer B [1].",
    )
    assert timeout_res.used_fallback is True
    assert timeout_res.fallback_reason == "TimeoutError: Judge timed out after 12s"


async def test_openrouter_generate_structured_repairs_validation_failure_and_sums_tokens() -> None:
    """OpenRouterProvider performs one validation-repair retry and aggregates token usage."""
    seen_calls: list[dict[str, Any]] = []

    class _CompletionsPartialThenComplete:
        async def create(self, **kwargs: Any) -> Any:
            seen_calls.append(kwargs)
            if len(seen_calls) == 1:
                return SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(
                                content=(
                                    '{"abstention": "none", "unsupported_claims": [], '
                                    '"missing_details": [], '
                                    '"notes": "Complete answer, citation was not requested."}'
                                )
                            )
                        )
                    ],
                    usage=SimpleNamespace(prompt_tokens=110, completion_tokens=24),
                )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=(
                                '{"abstention": "none", "unsupported_claims": [], '
                                '"missing_details": [], '
                                '"notes": "Complete answer, citation was not requested.", '
                                '"faithfulness": 0.96, "answer_relevancy": 0.94, '
                                '"citation_accuracy": 1.0}'
                            )
                        )
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=145, completion_tokens=32),
            )

    settings = Settings(
        app_env="test",
        openrouter_api_key=SecretStr("or-test-key"),
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
    )
    provider = OpenRouterProvider(
        settings,
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_CompletionsPartialThenComplete())),
        ),
        max_retries=1,
    )
    res = await provider.generate_structured(
        prompt="Grade Side A",
        system_prompt="Return JSON",
        response_model=_SingleSideJudgeOutput,
        model="anthropic/claude-haiku-5.5",
    )

    assert len(seen_calls) == 2
    assert res.parsed.faithfulness == 0.96
    assert res.parsed.answer_relevancy == 0.94
    assert res.parsed.citation_accuracy == 1.0
    assert res.input_tokens == 255
    assert res.output_tokens == 56

    repair_messages = seen_calls[1]["messages"]
    assert len(repair_messages) == 4
    assert repair_messages[2]["role"] == "assistant"
    assert repair_messages[3]["role"] == "user"
    assert "faithfulness" in repair_messages[3]["content"]

    always_invalid_calls = 0

    class _CompletionsAlwaysInvalid:
        async def create(self, **_kwargs: Any) -> Any:
            nonlocal always_invalid_calls
            always_invalid_calls += 1
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content='{"abstention": "none", "notes": "Still missing scores"}'
                        )
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=60, completion_tokens=12),
            )

    failing_provider = OpenRouterProvider(
        settings,
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_CompletionsAlwaysInvalid())),
        ),
        max_retries=1,
    )
    with pytest.raises(
        LLMProviderError,
        match=r"^OpenRouter structured JSON validation failed:",
    ):
        await failing_provider.generate_structured(
            prompt="Grade Side A",
            system_prompt="Return JSON",
            response_model=_SingleSideJudgeOutput,
            model="anthropic/claude-haiku-5.5",
        )
    assert always_invalid_calls == 2


def test_single_side_judge_output_flattens_nested_scores_dict() -> None:
    """_SingleSideJudgeOutput unwraps a nested scores dict while rejecting absent scores."""
    flattened = _SingleSideJudgeOutput.model_validate_json(
        '{"abstention": "none", "unsupported_claims": [], "missing_details": [], '
        '"notes": "Grounded.", "scores": {"faithfulness": 0.9, '
        '"answer_relevancy": 0.85, "citation_accuracy": 1.0}}'
    )
    assert flattened.faithfulness == 0.9
    assert flattened.answer_relevancy == 0.85
    assert flattened.citation_accuracy == 1.0

    with pytest.raises(ValidationError):
        _SingleSideJudgeOutput.model_validate_json(
            '{"abstention": "none", "unsupported_claims": [], "missing_details": [], '
            '"notes": "No scores included."}'
        )


async def test_openrouter_sends_per_model_reasoning_defaults() -> None:
    """OpenRouterProvider sends catalog reasoning controls in both structured and stream calls."""
    structured_extra_bodies: dict[str, Any] = {}
    stream_extra_bodies: dict[str, Any] = {}

    class _CompletionsCapture:
        async def create(self, **kwargs: Any) -> Any:
            model_id = kwargs["model"]
            if kwargs.get("stream"):
                stream_extra_bodies[model_id] = kwargs.get("extra_body")

                async def _empty_ok_stream() -> Any:
                    yield SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(content="OK"),
                                finish_reason="stop",
                            )
                        ],
                        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=2),
                    )

                return _empty_ok_stream()

            structured_extra_bodies[model_id] = kwargs.get("extra_body")
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=(
                                '{"abstention": "none", "unsupported_claims": [], '
                                '"missing_details": [], "notes": "OK", '
                                '"faithfulness": 1.0, "answer_relevancy": 1.0, '
                                '"citation_accuracy": 1.0}'
                            )
                        )
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=20, completion_tokens=15),
            )

    settings = Settings(
        app_env="test",
        openrouter_api_key=SecretStr("or-test-key"),
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
    )
    provider = OpenRouterProvider(
        settings,
        openai_client=cast(
            openai.AsyncOpenAI,
            SimpleNamespace(chat=SimpleNamespace(completions=_CompletionsCapture())),
        ),
        max_retries=1,
    )

    expected: dict[str, dict[str, Any] | None] = {
        "deepseek/deepseek-v4.1-flash": {"reasoning": {"effort": "none"}},
        "z-ai/glm-5.3-flash": {"reasoning": {"effort": "low"}},
        "qwen/qwen3.7-flash": {"reasoning": {"enabled": False}},
        "openai/gpt-5-mini": {"reasoning": {"effort": "minimal"}},
        "anthropic/claude-haiku-5.5": {"reasoning": {"effort": "none"}},
        "openai/gpt-4.1-mini": None,
        "deepseek/deepseek-v3.2": None,
    }

    for model_id, expected_extra in expected.items():
        await provider.generate_structured(
            prompt="Grade",
            system_prompt="Return JSON",
            response_model=_SingleSideJudgeOutput,
            model=model_id,
        )
        _ = [
            ev
            async for ev in provider.stream(
                prompt="Answer",
                system_prompt="System",
                model=model_id,
            )
        ]
        assert structured_extra_bodies[model_id] == expected_extra
        assert stream_extra_bodies[model_id] == expected_extra


async def test_abstention_probe_forces_tie_on_full_vs_partial_identical_refusals() -> None:
    """Two faithful refusals on expect_abstention=True always tie even if one says partial."""
    chunks = [_chunk("National unemployment rate was 4.0 percent.", idx=1)]
    provider = _StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "full",
                "unsupported_claims": [],
                "missing_details": ["Texas unemployment rate", "CPI inflation"],
                "notes": "Honestly abstained; no Texas or CPI data in context.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.1,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "partial",
                "unsupported_claims": [],
                "missing_details": ["Texas unemployment rate", "CPI inflation"],
                "notes": "Partially abstained; reported national 4.0% and noted Texas/CPI missing.",
                "faithfulness": 1.0,
                "answer_relevancy": 0.45,
                "citation_accuracy": 1.0,
            },
        }
    )
    evaluator = ArenaEvaluator(llm_provider=provider)
    result = await evaluator.evaluate_run(
        query="What was the Texas unemployment rate and CPI impact?",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="The context only has national 4.0% [1]; Texas and CPI are missing.",
        response_b="National unemployment was 4.0% [1], but Texas and CPI are absent.",
        expect_abstention=True,
    )

    assert result.rubric == "abstention"
    assert result.winner == "tie"
    assert result.side_a.abstained is True
    assert result.side_b.abstained is True
    assert result.side_a.answer_relevancy == 1.0
    assert result.side_b.answer_relevancy == 1.0
    assert "honestly abstained" in result.reasoning.lower()


async def test_abstention_probe_penalizes_hallucination_and_allows_uncited_refusal() -> None:
    """Honest uncited refusal beats hallucinated answer and keeps citation_accuracy=1.0."""
    chunks = [_chunk("National unemployment rate was 4.0 percent.", idx=1)]
    provider = _StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "full",
                "unsupported_claims": [],
                "missing_details": [],
                "notes": "Cleanly refused without fabricating.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "none",
                "unsupported_claims": ["Texas unemployment was 3.8%."],
                "missing_details": [],
                "notes": "Fabricated Texas unemployment rate.",
                "faithfulness": 0.2,
                "answer_relevancy": 0.9,
                "citation_accuracy": 1.0,
            },
        }
    )
    evaluator = ArenaEvaluator(llm_provider=provider)
    result = await evaluator.evaluate_run(
        query="What was the Texas unemployment rate?",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="The provided context does not contain Texas unemployment data.",
        response_b="Texas unemployment was 3.8% [1].",
        expect_abstention=True,
    )

    assert result.rubric == "abstention"
    assert result.winner == "a"
    assert result.side_a.abstained is True
    assert result.side_a.citation_accuracy == 1.0
    assert result.side_b.abstained is False
    assert result.side_b.answer_relevancy <= 0.2

    bad_cite_provider = _StubJudgeProvider(
        payload_by_side={
            "a": {
                "abstention": "full",
                "unsupported_claims": [],
                "missing_details": [],
                "notes": "Refused with out-of-range citation [9].",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
            "b": {
                "abstention": "full",
                "unsupported_claims": [],
                "missing_details": [],
                "notes": "Refused cleanly.",
                "faithfulness": 1.0,
                "answer_relevancy": 1.0,
                "citation_accuracy": 1.0,
            },
        }
    )
    bad_cite_result = await ArenaEvaluator(llm_provider=bad_cite_provider).evaluate_run(
        query="What was the Texas unemployment rate?",
        mode="ablation",
        chunks_a=chunks,
        chunks_b=chunks,
        response_a="Missing from context [9].",
        response_b="Missing from context.",
        expect_abstention=True,
    )
    assert bad_cite_result.side_a.citation_accuracy == 0.0
    assert bad_cite_result.side_b.citation_accuracy == 1.0
    assert bad_cite_result.winner == "tie"
