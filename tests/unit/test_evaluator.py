"""Unit tests for programmatic citation auditing, ArenaEvaluator, and Langfuse adapter."""

from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import openai
from pydantic import BaseModel, SecretStr

from chunk_me.core.config import Settings
from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle
from chunk_me.schemas.retrieval import RetrievedChunk
from chunk_me.services.evaluator import ArenaEvaluator, check_citations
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
                "is_abstention": False,
                "unsupported_claims": [],
                "notes": "Well-grounded with exact citations.",
                "faithfulness": 0.94,
                "answer_relevancy": 0.92,
                "citation_accuracy": 0.95,
            },
            "b": {
                "is_abstention": False,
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
            "is_abstention": False,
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
                "is_abstention": True,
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
        judge_model="openai/gpt-4o-mini",
    )

    assert gemini_judge.calls == 0
    assert openrouter_judge.calls == 2
    assert openrouter_judge.models == ["openai/gpt-4o-mini", "openai/gpt-4o-mini"]
    assert result.judge_model == "openai/gpt-4o-mini"
    assert result.side_a.faithfulness == 1.0
    assert result.side_a.citation_accuracy == 1.0
    # Side B hit judge error -> fallback score only on Side B
    assert result.used_fallback is True
    assert result.side_b.faithfulness == 0.75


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
        model="openai/gpt-4o-mini",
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
        model="openai/gpt-4o-mini",
        temperature=0.0,
    )

    assert len(captured_kwargs) == 3
    assert captured_kwargs[0]["temperature"] is openai.omit
    assert captured_kwargs[1]["temperature"] is openai.omit
    assert captured_kwargs[2]["temperature"] == 0.0
    assert events[-1].is_final is True
