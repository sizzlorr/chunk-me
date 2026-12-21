"""Unit tests for programmatic citation auditing, schema parsing, and fallback sanitization."""

import pytest
from pydantic import ValidationError

from chunk_me.services.evaluator import (
    ArenaEvaluator,
    _SingleSideJudgeOutput,
    check_citations,
    sanitize_fallback_reason,
)
from chunk_me.services.llm.base import LLMProviderError
from tests.unit.evaluator_fixtures import StubJudgeProvider, make_chunk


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
    provider = StubJudgeProvider(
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
        make_chunk(long_chunk),
        make_chunk("k defaults to 60.", idx=1),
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


async def test_evaluator_adaptive_rubric_and_full_long_chunk_context() -> None:
    """strict_citations=False switches winner rubric to 55/45 and skips chunk truncation."""
    provider = StubJudgeProvider(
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
    chunks = [make_chunk(giant_chunk)]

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

    chunks = [make_chunk("Evidence passage.")]
    err_provider = StubJudgeProvider(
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

    timeout_provider = StubJudgeProvider(error=TimeoutError())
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
