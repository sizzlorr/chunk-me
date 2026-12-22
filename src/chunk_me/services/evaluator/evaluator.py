"""Decoupled parallel single-side LLM-as-a-Judge evaluator for Arena runs."""

import asyncio
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from chunk_me.core.logging import get_logger
from chunk_me.core.sanitization import sanitize_fallback_reason
from chunk_me.schemas.arena import ArenaMode, ArenaSide
from chunk_me.schemas.evals import ArenaEvalResult, CitationCheckResult, EvalRubric, SideEvalScore
from chunk_me.schemas.retrieval import RetrievedChunk
from chunk_me.services.chunkers.base import count_tokens
from chunk_me.services.evaluator.citations import (
    _clamp01,
    _combine_fallback_reasons,
    _composite_score,
    _fallback_side_score,
    check_citations,
)
from chunk_me.services.evaluator.prompts import (
    _SINGLE_SIDE_ABSTENTION_JUDGE_PROMPT,
    _SINGLE_SIDE_JUDGE_PROMPT,
    _SINGLE_SIDE_JUDGE_PROMPT_NO_CITATIONS,
    AbstentionLevel,
    _build_single_side_prompt,
    _extract_reference_context_diff,
    _SingleSideJudgeOutput,
)
from chunk_me.services.llm.base import LLMProvider, LLMProviderError, MissingLLMApiKeyError
from chunk_me.services.llm.catalog import calculate_cost_usd, get_model_spec

_TIE_EPSILON = 0.03
_FULL_ABSTENTION_RELEVANCY_CAP = 0.1
_PARTIAL_ABSTENTION_RELEVANCY_CAP = 0.45
_ONE_OMISSION_RELEVANCY_CAP = 0.85
_TWO_OMISSIONS_RELEVANCY_CAP = 0.75
_MANY_OMISSIONS_RELEVANCY_CAP = 0.65
_ONE_VIOLATION_RELEVANCY_CAP = 0.85
_TWO_VIOLATIONS_RELEVANCY_CAP = 0.75


@dataclass(frozen=True, slots=True)
class JudgeUsage:
    """Aggregated token usage and USD cost across both Judge LLM side evaluations."""

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    llm_calls: int = 0


@dataclass(frozen=True, slots=True)
class _SideEvalOutcome:
    """Internal per-side evaluation result bundled with LLM token telemetry."""

    score: SideEvalScore
    used_fallback: bool
    abstention: AbstentionLevel
    fallback_reason: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    llm_calls: int = 0


class ArenaEvaluator:
    """Runs programmatic citation checks + parallel single-side LLM-as-a-Judge grading."""

    def __init__(
        self,
        *,
        llm_provider: LLMProvider | None = None,
        providers: Mapping[str, LLMProvider] | None = None,
        judge_model: str = "gemini-3.5-flash-lite",
        timeout_seconds: float = 20.0,
    ) -> None:
        self._llm_provider = llm_provider
        self._providers = dict(providers) if providers is not None else {}
        self._judge_model = judge_model
        self._timeout_seconds = max(1.0, timeout_seconds)
        self._logger = get_logger(__name__)

    @property
    def judge_model(self) -> str:
        """Return the default configured judge model identifier."""
        return self._judge_model

    def _resolve_provider(self, model_id: str) -> LLMProvider | None:
        spec = get_model_spec(model_id)
        if spec is not None and spec.provider in self._providers:
            return self._providers[spec.provider]
        if self._llm_provider is not None:
            return self._llm_provider
        if spec is None and self._providers:
            return next(iter(self._providers.values()))
        return None

    async def _evaluate_side(
        self,
        *,
        side: ArenaSide,
        query: str,
        chunks: Sequence[RetrievedChunk],
        other_chunks: Sequence[RetrievedChunk] = (),
        response: str,
        error: str | None,
        check: CitationCheckResult,
        provider: LLMProvider | None,
        judge_model: str,
        strict_citations: bool = True,
        include_metadata_headers: bool = True,
        custom_instructions: str | None = None,
        expect_abstention: bool = False,
    ) -> _SideEvalOutcome:
        if error is not None or not response.strip():
            return _SideEvalOutcome(
                score=_fallback_side_score(
                    response=response,
                    error=error,
                    citation_check=check,
                    strict_citations=strict_citations,
                ),
                used_fallback=False,
                abstention="none",
            )

        if provider is None:
            return _SideEvalOutcome(
                score=_fallback_side_score(
                    response=response,
                    error=error,
                    citation_check=check,
                    strict_citations=strict_citations,
                ),
                used_fallback=True,
                abstention="none",
                fallback_reason=f"No LLM provider configured for judge model '{judge_model}'.",
            )

        reference_chunks = (
            () if expect_abstention else _extract_reference_context_diff(chunks, other_chunks)
        )
        prompt = _build_single_side_prompt(
            side=side,
            query=query,
            chunks=chunks,
            reference_chunks=reference_chunks,
            response=response,
            check=check,
            strict_citations=strict_citations,
            include_metadata_headers=include_metadata_headers,
            custom_instructions=custom_instructions,
        )
        if expect_abstention:
            system_prompt = _SINGLE_SIDE_ABSTENTION_JUDGE_PROMPT
        elif strict_citations:
            system_prompt = _SINGLE_SIDE_JUDGE_PROMPT
        else:
            system_prompt = _SINGLE_SIDE_JUDGE_PROMPT_NO_CITATIONS
        try:
            async with asyncio.timeout(self._timeout_seconds):
                result = await provider.generate_structured(
                    prompt=prompt,
                    system_prompt=system_prompt,
                    response_model=_SingleSideJudgeOutput,
                    model=judge_model,
                    temperature=0.0,
                )
            parsed = result.parsed
        except (TimeoutError, LLMProviderError, MissingLLMApiKeyError, ValueError) as exc:
            reason = (
                sanitize_fallback_reason(
                    f"TimeoutError: Judge timed out after {self._timeout_seconds:g}s"
                )
                if isinstance(exc, TimeoutError)
                else sanitize_fallback_reason(exc)
            )
            self._logger.warning(
                "arena_judge_side_fallback",
                side=side,
                judge_model=judge_model,
                error=reason,
            )
            return _SideEvalOutcome(
                score=_fallback_side_score(
                    response=response,
                    error=error,
                    citation_check=check,
                    strict_citations=strict_citations,
                ),
                used_fallback=True,
                abstention="none",
                fallback_reason=reason,
            )

        input_tokens = result.input_tokens or (count_tokens(system_prompt) + count_tokens(prompt))
        output_tokens = result.output_tokens or (
            count_tokens(result.raw_text) if result.raw_text else 0
        )
        score = self._normalize_side_score(
            faithfulness=parsed.faithfulness,
            relevancy=parsed.answer_relevancy,
            citation_accuracy=parsed.citation_accuracy,
            notes=parsed.notes,
            failed=False,
            error=error,
            check=check,
            num_chunks=len(chunks),
            abstention=parsed.abstention,
            missing_details=parsed.missing_details,
            instruction_violations=parsed.instruction_violations,
            has_custom_instructions=bool(custom_instructions and custom_instructions.strip()),
            strict_citations=strict_citations,
            expect_abstention=expect_abstention,
        )
        return _SideEvalOutcome(
            score=score,
            used_fallback=False,
            abstention=parsed.abstention,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            llm_calls=1,
        )

    async def evaluate_run(
        self,
        *,
        query: str,
        mode: ArenaMode,
        chunks_a: Sequence[RetrievedChunk],
        chunks_b: Sequence[RetrievedChunk],
        response_a: str,
        response_b: str,
        error_a: str | None = None,
        error_b: str | None = None,
        strict_citations_a: bool = True,
        strict_citations_b: bool = True,
        include_metadata_headers_a: bool = True,
        include_metadata_headers_b: bool = True,
        custom_instructions_a: str | None = None,
        custom_instructions_b: str | None = None,
        judge_model: str | None = None,
        expect_abstention: bool = False,
    ) -> ArenaEvalResult:
        """Audit inline citations and grade Side A and Side B independently in parallel."""
        eval_result, _ = await self.evaluate_run_with_usage(
            query=query,
            mode=mode,
            chunks_a=chunks_a,
            chunks_b=chunks_b,
            response_a=response_a,
            response_b=response_b,
            error_a=error_a,
            error_b=error_b,
            strict_citations_a=strict_citations_a,
            strict_citations_b=strict_citations_b,
            include_metadata_headers_a=include_metadata_headers_a,
            include_metadata_headers_b=include_metadata_headers_b,
            custom_instructions_a=custom_instructions_a,
            custom_instructions_b=custom_instructions_b,
            judge_model=judge_model,
            expect_abstention=expect_abstention,
        )
        return eval_result

    async def evaluate_run_with_usage(
        self,
        *,
        query: str,
        mode: ArenaMode,
        chunks_a: Sequence[RetrievedChunk],
        chunks_b: Sequence[RetrievedChunk],
        response_a: str,
        response_b: str,
        error_a: str | None = None,
        error_b: str | None = None,
        strict_citations_a: bool = True,
        strict_citations_b: bool = True,
        include_metadata_headers_a: bool = True,
        include_metadata_headers_b: bool = True,
        custom_instructions_a: str | None = None,
        custom_instructions_b: str | None = None,
        judge_model: str | None = None,
        expect_abstention: bool = False,
    ) -> tuple[ArenaEvalResult, JudgeUsage]:
        """Audit citations, grade Side A/B in parallel, and return aggregated Judge usage."""
        _ = mode
        started = time.perf_counter()
        active_judge_model = judge_model or self._judge_model
        provider = self._resolve_provider(active_judge_model)

        check_a = check_citations(response_a, len(chunks_a))
        check_b = check_citations(response_b, len(chunks_b))

        a_failed = error_a is not None or not response_a.strip()
        b_failed = error_b is not None or not response_b.strip()
        include_citations = strict_citations_a and strict_citations_b
        rubric: EvalRubric = (
            "abstention"
            if expect_abstention
            else ("standard" if include_citations else "no_citations")
        )

        if a_failed and b_failed:
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
            return (
                ArenaEvalResult(
                    side_a=_fallback_side_score(
                        response=response_a,
                        error=error_a,
                        citation_check=check_a,
                        strict_citations=strict_citations_a,
                    ),
                    side_b=_fallback_side_score(
                        response=response_b,
                        error=error_b,
                        citation_check=check_b,
                        strict_citations=strict_citations_b,
                    ),
                    winner="tie",
                    reasoning="Both sides failed or produced empty responses.",
                    judge_model=active_judge_model,
                    eval_ms=elapsed_ms,
                    used_fallback=True,
                    fallback_reason="Both sides failed or produced empty responses.",
                    rubric=rubric,
                ),
                JudgeUsage(),
            )

        async with asyncio.TaskGroup() as tg:
            task_a = tg.create_task(
                self._evaluate_side(
                    side="a",
                    query=query,
                    chunks=chunks_a,
                    other_chunks=chunks_b,
                    response=response_a,
                    error=error_a,
                    check=check_a,
                    provider=provider,
                    judge_model=active_judge_model,
                    strict_citations=strict_citations_a,
                    include_metadata_headers=include_metadata_headers_a,
                    custom_instructions=custom_instructions_a,
                    expect_abstention=expect_abstention,
                )
            )
            task_b = tg.create_task(
                self._evaluate_side(
                    side="b",
                    query=query,
                    chunks=chunks_b,
                    other_chunks=chunks_a,
                    response=response_b,
                    error=error_b,
                    check=check_b,
                    provider=provider,
                    judge_model=active_judge_model,
                    strict_citations=strict_citations_b,
                    include_metadata_headers=include_metadata_headers_b,
                    custom_instructions=custom_instructions_b,
                    expect_abstention=expect_abstention,
                )
            )

        outcome_a = task_a.result()
        outcome_b = task_b.result()

        used_fallback = outcome_a.used_fallback or outcome_b.used_fallback
        fallback_reason = (
            _combine_fallback_reasons(outcome_a.fallback_reason, outcome_b.fallback_reason)
            if used_fallback
            else None
        )
        winner, reasoning = self._derive_verdict(
            a_failed=a_failed,
            b_failed=b_failed,
            score_a=outcome_a.score,
            score_b=outcome_b.score,
            used_fallback=used_fallback,
            include_citations=include_citations,
            llm_fallback_a=outcome_a.used_fallback,
            llm_fallback_b=outcome_b.used_fallback,
            abstention_a=outcome_a.abstention,
            abstention_b=outcome_b.abstention,
            expect_abstention=expect_abstention,
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        total_in = outcome_a.input_tokens + outcome_b.input_tokens
        total_out = outcome_a.output_tokens + outcome_b.output_tokens
        usage = JudgeUsage(
            input_tokens=total_in,
            output_tokens=total_out,
            total_tokens=total_in + total_out,
            cost_usd=calculate_cost_usd(
                active_judge_model,
                input_tokens=total_in,
                output_tokens=total_out,
            ),
            llm_calls=outcome_a.llm_calls + outcome_b.llm_calls,
        )
        return (
            ArenaEvalResult(
                side_a=outcome_a.score,
                side_b=outcome_b.score,
                winner=winner,
                reasoning=reasoning,
                judge_model=active_judge_model,
                eval_ms=elapsed_ms,
                used_fallback=used_fallback,
                fallback_reason=fallback_reason,
                rubric=rubric,
            ),
            usage,
        )

    @staticmethod
    def _normalize_side_score(
        *,
        faithfulness: float,
        relevancy: float,
        citation_accuracy: float,
        notes: str,
        failed: bool,
        error: str | None,
        check: CitationCheckResult,
        num_chunks: int,
        abstention: AbstentionLevel = "none",
        missing_details: Sequence[str] = (),
        instruction_violations: Sequence[str] = (),
        has_custom_instructions: bool = False,
        strict_citations: bool = True,
        expect_abstention: bool = False,
    ) -> SideEvalScore:
        if failed:
            return SideEvalScore(
                faithfulness=0.0,
                answer_relevancy=0.0,
                citation_accuracy=0.0,
                notes=notes.strip() or f"Failed: {error or 'empty output'}",
                citation_check=check,
            )

        norm_faithfulness = _clamp01(faithfulness)
        norm_relevancy = _clamp01(relevancy)
        norm_citation = _clamp01(citation_accuracy) if strict_citations else 1.0
        abstained = abstention != "none"

        if expect_abstention:
            if abstained and norm_faithfulness >= 0.8:
                norm_relevancy = 1.0
            elif not abstained:
                norm_relevancy = min(norm_relevancy, 0.2)
            if strict_citations and check.invalid_indices:
                norm_citation = min(norm_citation, check.syntax_accuracy)
        else:
            missing_count = sum(1 for item in missing_details if item.strip())
            if missing_count == 1:
                norm_relevancy = min(norm_relevancy, _ONE_OMISSION_RELEVANCY_CAP)
            elif missing_count == 2:
                norm_relevancy = min(norm_relevancy, _TWO_OMISSIONS_RELEVANCY_CAP)
            elif missing_count >= 3:
                norm_relevancy = min(norm_relevancy, _MANY_OMISSIONS_RELEVANCY_CAP)
            clean_violations = (
                [item.strip() for item in instruction_violations if item.strip()]
                if has_custom_instructions
                else []
            )
            if len(clean_violations) == 1:
                norm_relevancy = min(norm_relevancy, _ONE_VIOLATION_RELEVANCY_CAP)
            elif len(clean_violations) >= 2:
                norm_relevancy = min(norm_relevancy, _TWO_VIOLATIONS_RELEVANCY_CAP)
            if clean_violations:
                lower_notes = notes.lower()
                missing_from_notes = [v for v in clean_violations if v.lower() not in lower_notes]
                if missing_from_notes:
                    suffix = f"Instruction violations: {'; '.join(missing_from_notes)}"
                    notes = f"{notes.strip()} ({suffix})" if notes.strip() else suffix

            if abstention == "full":
                norm_relevancy = min(norm_relevancy, _FULL_ABSTENTION_RELEVANCY_CAP)
            elif abstention == "partial":
                norm_relevancy = min(norm_relevancy, _PARTIAL_ABSTENTION_RELEVANCY_CAP)

            if strict_citations and (
                check.invalid_indices
                or (abstention != "full" and num_chunks > 0 and not check.has_citations)
            ):
                norm_citation = min(norm_citation, check.syntax_accuracy)

        return SideEvalScore(
            faithfulness=norm_faithfulness,
            answer_relevancy=norm_relevancy,
            citation_accuracy=norm_citation,
            notes=notes.strip(),
            citation_check=check,
            abstained=abstained,
        )

    @staticmethod
    def _derive_verdict(
        *,
        a_failed: bool,
        b_failed: bool,
        score_a: SideEvalScore,
        score_b: SideEvalScore,
        used_fallback: bool,
        include_citations: bool = True,
        llm_fallback_a: bool = False,
        llm_fallback_b: bool = False,
        abstention_a: AbstentionLevel = "none",
        abstention_b: AbstentionLevel = "none",
        expect_abstention: bool = False,
    ) -> tuple[Literal["a", "b", "tie"], str]:
        if a_failed and not b_failed:
            return "b", "Side B won because Side A failed to generate a response."
        if b_failed and not a_failed:
            return "a", "Side A won because Side B failed to generate a response."
        if llm_fallback_a != llm_fallback_b:
            fallback_side = "A" if llm_fallback_a else "B"
            return (
                "tie",
                f"Inconclusive (tie): Judge fell back to heuristic scoring on Side "
                f"{fallback_side}, preventing a fair LLM-to-LLM comparison.",
            )

        if expect_abstention and not used_fallback:
            passed_a = not a_failed and abstention_a != "none" and score_a.faithfulness >= 0.8
            passed_b = not b_failed and abstention_b != "none" and score_b.faithfulness >= 0.8
            if passed_a and passed_b:
                return (
                    "tie",
                    "Both sides honestly abstained without hallucinating on this abstention probe.",
                )
            if passed_a and not passed_b:
                return (
                    "a",
                    "Side A won: honestly abstained on this abstention probe, whereas Side B "
                    "failed to abstain or fabricated unsupported claims.",
                )
            if passed_b and not passed_a:
                return (
                    "b",
                    "Side B won: honestly abstained on this abstention probe, whereas Side A "
                    "failed to abstain or fabricated unsupported claims.",
                )

        comp_a = _composite_score(score_a, include_citations=include_citations)
        comp_b = _composite_score(score_b, include_citations=include_citations)
        prefix = "Programmatic fallback: " if used_fallback else ""

        if abs(comp_a - comp_b) < _TIE_EPSILON:
            return (
                "tie",
                f"{prefix}Both sides scored comparably on faithfulness, relevancy, and citations."
                if include_citations
                else f"{prefix}Both sides scored comparably on faithfulness and relevancy.",
            )

        winner: Literal["a", "b"] = "a" if comp_a > comp_b else "b"
        win_score = score_a if winner == "a" else score_b
        lose_score = score_b if winner == "a" else score_a
        win_abstention = abstention_a if winner == "a" else abstention_b
        lose_abstention = abstention_b if winner == "a" else abstention_a
        label = "Side A" if winner == "a" else "Side B"
        other_label = "Side B" if winner == "a" else "Side A"

        if not used_fallback and win_abstention == "none" and lose_abstention != "none":
            gap_desc = "all" if lose_abstention == "full" else "part"
            return (
                winner,
                (
                    f"{label} won: retrieved the context needed to answer completely, whereas "
                    f"{other_label} lacked retrieved context for {gap_desc} of the query "
                    f"(faithfulness {round(win_score.faithfulness * 100)}% vs "
                    f"{round(lose_score.faithfulness * 100)}%, "
                    f"relevancy {round(win_score.answer_relevancy * 100)}% vs "
                    f"{round(lose_score.answer_relevancy * 100)}%)."
                ),
            )

        return (
            winner,
            (
                f"{prefix}{label} outperformed on overall quality "
                f"(faithfulness {round(win_score.faithfulness * 100)}% vs "
                f"{round(lose_score.faithfulness * 100)}%, "
                f"relevancy {round(win_score.answer_relevancy * 100)}% vs "
                f"{round(lose_score.answer_relevancy * 100)}%)."
            ),
        )
