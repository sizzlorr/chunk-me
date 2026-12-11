"""Programmatic citation auditing and fast structured LLM-as-a-Judge Arena evaluation."""

import asyncio
import re
import time
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, Field

from chunk_me.core.logging import get_logger
from chunk_me.schemas.arena import ArenaMode
from chunk_me.schemas.evals import ArenaEvalResult, CitationCheckResult, SideEvalScore
from chunk_me.schemas.retrieval import RetrievedChunk
from chunk_me.services.llm.base import LLMProvider, LLMProviderError, MissingLLMApiKeyError

_CODE_SEGMENT_RE = re.compile(r"```[\s\S]*?```|`[^`\n]+`")
_CITATION_GROUP_RE = re.compile(r"(?<!!)\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\](?!\(|:)")
_CHUNK_EXCERPT_CHARS = 600

_JUDGE_SYSTEM_PROMPT = (
    "You are an impartial, strict RAG evaluation judge comparing two assistant answers "
    "(Side A and Side B) against retrieved evidence passages.\n"
    "Score each side on [0.0, 1.0]:\n"
    "- faithfulness: every factual claim is directly supported by that side's retrieved chunks "
    "(1.0 = fully grounded, 0.0 = fabricated/unsupported or failed).\n"
    "- answer_relevancy: directly and completely answers the user's query.\n"
    "- citation_accuracy: inline [n] citations accurately point to supporting chunk numbers "
    "(penalize uncited factual claims or out-of-range indices).\n"
    "Choose overall winner ('a', 'b', or 'tie' when both are essentially equal or both failed). "
    "Keep reasoning and per-side notes concise (1-2 sentences)."
)


class _JudgeLLMOutput(BaseModel):
    """Flat structured-output schema for fast Gemini Flash judge verdicts."""

    faithfulness_a: float = Field(ge=0.0, le=1.0)
    answer_relevancy_a: float = Field(ge=0.0, le=1.0)
    citation_accuracy_a: float = Field(ge=0.0, le=1.0)
    notes_a: str = ""
    faithfulness_b: float = Field(ge=0.0, le=1.0)
    answer_relevancy_b: float = Field(ge=0.0, le=1.0)
    citation_accuracy_b: float = Field(ge=0.0, le=1.0)
    notes_b: str = ""
    winner: Literal["a", "b", "tie"]
    reasoning: str = Field(min_length=1)


def _clamp01(value: float) -> float:
    return round(max(0.0, min(1.0, float(value))), 3)


def check_citations(answer: str, num_chunks: int) -> CitationCheckResult:
    """Audit inline numeric citations ``[n]`` and ``[n, m]`` against ``1..num_chunks``."""
    cleaned = _CODE_SEGMENT_RE.sub(" ", answer)
    occurrences: list[int] = []
    for match in _CITATION_GROUP_RE.finditer(cleaned):
        for raw_num in re.split(r"\s*[,;]\s*", match.group(1)):
            if raw_num.strip().isdigit():
                occurrences.append(int(raw_num.strip()))

    unique_cited = sorted(set(occurrences))
    valid_unique = [idx for idx in unique_cited if 1 <= idx <= num_chunks]
    invalid_unique = [idx for idx in unique_cited if idx < 1 or idx > num_chunks]
    total_citations = len(occurrences)
    has_citations = total_citations > 0

    if total_citations > 0:
        valid_occurrences = sum(1 for idx in occurrences if 1 <= idx <= num_chunks)
        syntax_accuracy = round(valid_occurrences / total_citations, 3)
    elif not answer.strip() or num_chunks <= 0:
        syntax_accuracy = 1.0
    else:
        syntax_accuracy = 0.0

    return CitationCheckResult(
        cited_indices=unique_cited,
        valid_indices=valid_unique,
        invalid_indices=invalid_unique,
        total_citations=total_citations,
        has_citations=has_citations,
        syntax_accuracy=syntax_accuracy,
    )


def _format_passages(chunks: Sequence[RetrievedChunk]) -> str:
    if not chunks:
        return "(no chunks retrieved)"
    lines: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        text = " ".join(chunk.content.split())
        if len(text) > _CHUNK_EXCERPT_CHARS:
            text = text[: _CHUNK_EXCERPT_CHARS - 3].rstrip() + "..."
        lines.append(f"[{idx}] {text}")
    return "\n".join(lines)


def _build_judge_prompt(
    *,
    query: str,
    mode: ArenaMode,
    chunks_a: Sequence[RetrievedChunk],
    chunks_b: Sequence[RetrievedChunk],
    response_a: str,
    response_b: str,
    error_a: str | None,
    error_b: str | None,
    check_a: CitationCheckResult,
    check_b: CitationCheckResult,
) -> str:
    if mode == "model_comparison":
        context_section = f"Shared Retrieved Context:\n{_format_passages(chunks_a)}"
    else:
        context_section = (
            f"Side A Retrieved Context:\n{_format_passages(chunks_a)}\n\n"
            f"Side B Retrieved Context:\n{_format_passages(chunks_b)}"
        )

    ans_a = response_a.strip() if response_a.strip() else f"(No response; error={error_a})"
    ans_b = response_b.strip() if response_b.strip() else f"(No response; error={error_b})"

    return (
        f"Query:\n{query}\n\n"
        f"{context_section}\n\n"
        f"Side A Response (citation audit: valid={check_a.valid_indices}, "
        f"invalid={check_a.invalid_indices}, syntax_accuracy={check_a.syntax_accuracy}, "
        f"error={error_a}):\n{ans_a}\n\n"
        f"Side B Response (citation audit: valid={check_b.valid_indices}, "
        f"invalid={check_b.invalid_indices}, syntax_accuracy={check_b.syntax_accuracy}, "
        f"error={error_b}):\n{ans_b}"
    )


def _fallback_side_score(
    *,
    response: str,
    error: str | None,
    citation_check: CitationCheckResult,
) -> SideEvalScore:
    if error is not None or not response.strip():
        return SideEvalScore(
            faithfulness=0.0,
            answer_relevancy=0.0,
            citation_accuracy=0.0,
            notes=f"Side failed or returned empty text: {error or 'empty output'}.",
            citation_check=citation_check,
        )
    base_score = 0.75 if citation_check.has_citations else 0.5
    note = (
        "Programmatic fallback: valid citations present."
        if citation_check.has_citations and not citation_check.invalid_indices
        else "Programmatic fallback: missing or out-of-range inline citations."
    )
    return SideEvalScore(
        faithfulness=base_score,
        answer_relevancy=0.75,
        citation_accuracy=citation_check.syntax_accuracy,
        notes=note,
        citation_check=citation_check,
    )


class ArenaEvaluator:
    """Runs programmatic citation checks + structured LLM-as-a-Judge verdicts."""

    def __init__(
        self,
        *,
        llm_provider: LLMProvider | None,
        judge_model: str = "gemini-3.5-flash-lite",
        timeout_seconds: float = 12.0,
    ) -> None:
        self._llm_provider = llm_provider
        self._judge_model = judge_model
        self._timeout_seconds = max(1.0, timeout_seconds)
        self._logger = get_logger(__name__)

    @property
    def judge_model(self) -> str:
        """Return the configured judge model identifier."""
        return self._judge_model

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
    ) -> ArenaEvalResult:
        """Audit inline citations and compute a structured winner + per-side scorecard."""
        started = time.perf_counter()
        check_a = check_citations(response_a, len(chunks_a))
        check_b = check_citations(response_b, len(chunks_b))

        a_failed = error_a is not None or not response_a.strip()
        b_failed = error_b is not None or not response_b.strip()

        if a_failed and b_failed:
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
            return ArenaEvalResult(
                side_a=_fallback_side_score(
                    response=response_a, error=error_a, citation_check=check_a
                ),
                side_b=_fallback_side_score(
                    response=response_b, error=error_b, citation_check=check_b
                ),
                winner="tie",
                reasoning="Both sides failed or produced empty responses.",
                judge_model=self._judge_model,
                eval_ms=elapsed_ms,
                used_fallback=True,
            )

        if self._llm_provider is not None:
            prompt = _build_judge_prompt(
                query=query,
                mode=mode,
                chunks_a=chunks_a,
                chunks_b=chunks_b,
                response_a=response_a,
                response_b=response_b,
                error_a=error_a,
                error_b=error_b,
                check_a=check_a,
                check_b=check_b,
            )
            try:
                async with asyncio.timeout(self._timeout_seconds):
                    result = await self._llm_provider.generate_structured(
                        prompt=prompt,
                        system_prompt=_JUDGE_SYSTEM_PROMPT,
                        response_model=_JudgeLLMOutput,
                        model=self._judge_model,
                        temperature=0.0,
                    )
                parsed = result.parsed
                score_a = self._normalize_side_score(
                    faithfulness=parsed.faithfulness_a,
                    relevancy=parsed.answer_relevancy_a,
                    citation_accuracy=parsed.citation_accuracy_a,
                    notes=parsed.notes_a,
                    failed=a_failed,
                    error=error_a,
                    check=check_a,
                    num_chunks=len(chunks_a),
                )
                score_b = self._normalize_side_score(
                    faithfulness=parsed.faithfulness_b,
                    relevancy=parsed.answer_relevancy_b,
                    citation_accuracy=parsed.citation_accuracy_b,
                    notes=parsed.notes_b,
                    failed=b_failed,
                    error=error_b,
                    check=check_b,
                    num_chunks=len(chunks_b),
                )
                winner = self._resolve_winner(
                    llm_winner=parsed.winner,
                    a_failed=a_failed,
                    b_failed=b_failed,
                )
                elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
                return ArenaEvalResult(
                    side_a=score_a,
                    side_b=score_b,
                    winner=winner,
                    reasoning=parsed.reasoning.strip(),
                    judge_model=self._judge_model,
                    eval_ms=elapsed_ms,
                    used_fallback=False,
                )
            except (TimeoutError, LLMProviderError, MissingLLMApiKeyError, ValueError) as exc:
                self._logger.warning("arena_judge_fallback", error=str(exc))

        score_a = _fallback_side_score(response=response_a, error=error_a, citation_check=check_a)
        score_b = _fallback_side_score(response=response_b, error=error_b, citation_check=check_b)
        fallback_winner = self._fallback_winner(
            a_failed=a_failed,
            b_failed=b_failed,
            score_a=score_a,
            score_b=score_b,
        )
        reasoning = (
            "Programmatic evaluation fallback: Side A succeeded while Side B failed."
            if b_failed and not a_failed
            else "Programmatic evaluation fallback: Side B succeeded while Side A failed."
            if a_failed and not b_failed
            else "Programmatic evaluation fallback based on citation grounding audit."
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return ArenaEvalResult(
            side_a=score_a,
            side_b=score_b,
            winner=fallback_winner,
            reasoning=reasoning,
            judge_model=self._judge_model,
            eval_ms=elapsed_ms,
            used_fallback=True,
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
    ) -> SideEvalScore:
        if failed:
            return SideEvalScore(
                faithfulness=0.0,
                answer_relevancy=0.0,
                citation_accuracy=0.0,
                notes=notes.strip() or f"Failed: {error or 'empty output'}",
                citation_check=check,
            )

        norm_citation = _clamp01(citation_accuracy)
        if check.invalid_indices or (num_chunks > 0 and not check.has_citations):
            norm_citation = min(norm_citation, check.syntax_accuracy)

        return SideEvalScore(
            faithfulness=_clamp01(faithfulness),
            answer_relevancy=_clamp01(relevancy),
            citation_accuracy=norm_citation,
            notes=notes.strip(),
            citation_check=check,
        )

    @staticmethod
    def _resolve_winner(
        *,
        llm_winner: Literal["a", "b", "tie"],
        a_failed: bool,
        b_failed: bool,
    ) -> Literal["a", "b", "tie"]:
        if a_failed and not b_failed:
            return "b"
        if b_failed and not a_failed:
            return "a"
        return llm_winner

    @staticmethod
    def _fallback_winner(
        *,
        a_failed: bool,
        b_failed: bool,
        score_a: SideEvalScore,
        score_b: SideEvalScore,
    ) -> Literal["a", "b", "tie"]:
        if a_failed and not b_failed:
            return "b"
        if b_failed and not a_failed:
            return "a"
        avg_a = (score_a.faithfulness + score_a.answer_relevancy + score_a.citation_accuracy) / 3.0
        avg_b = (score_b.faithfulness + score_b.answer_relevancy + score_b.citation_accuracy) / 3.0
        if abs(avg_a - avg_b) < 0.05:
            return "tie"
        return "a" if avg_a > avg_b else "b"
