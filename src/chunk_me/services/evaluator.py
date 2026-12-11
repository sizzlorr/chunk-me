"""Programmatic citation auditing and decoupled parallel LLM-as-a-Judge evaluation."""

import asyncio
import re
import time
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, Field

from chunk_me.core.logging import get_logger
from chunk_me.schemas.arena import ArenaMode, ArenaSide
from chunk_me.schemas.evals import ArenaEvalResult, CitationCheckResult, SideEvalScore
from chunk_me.schemas.retrieval import RetrievedChunk
from chunk_me.services.llm.base import LLMProvider, LLMProviderError, MissingLLMApiKeyError
from chunk_me.services.llm.catalog import get_model_spec

_CODE_SEGMENT_RE = re.compile(r"```[\s\S]*?```|`[^`\n]+`")
_CITATION_GROUP_RE = re.compile(r"(?<!!)\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\](?!\(|:)")
_MAX_CHUNK_CHARS = 12_000
_TIE_EPSILON = 0.03

_SINGLE_SIDE_JUDGE_PROMPT = (
    "You are an objective, calibrated RAG evaluation judge grading ONE assistant answer "
    "against its retrieved context passages.\n\n"
    "Rules:\n"
    "1. Natural paraphrasing, summarization, reasonable logical entailment, and combining "
    "facts across multiple retrieved chunks (e.g. [1, 2]) are VALID and faithful — do NOT "
    "require verbatim wording.\n"
    "2. An honest abstention stating that the retrieved passages do not contain enough "
    "information to answer should set is_abstention=true and faithfulness=1.0 (not 0.0).\n"
    "3. First list any genuinely unsupported or contradicted claims in unsupported_claims "
    "(quote each claim briefly, or return [] if every factual claim is entailed by the "
    "retrieved passages or chunk metadata).\n"
    "4. Write concise 1-2 sentence notes explaining your assessment BEFORE assigning scores.\n"
    "5. Score using these anchors on [0.0, 1.0]:\n"
    "   - faithfulness: 1.0 = all claims supported (unsupported_claims=[]); "
    "0.8 = minor ungrounded detail; 0.5 = mix of grounded and unsupported claims; "
    "0.2 = mostly unsupported; 0.0 = fabricated or contradicts context.\n"
    "   - answer_relevancy: 1.0 = directly and completely answers the query; "
    "0.7 = partially answers or misses secondary parts; 0.3 = tangential; 0.0 = off-topic.\n"
    "   - citation_accuracy: 1.0 = inline [n] citations accurately point to supporting "
    "passages (or is_abstention=true with no invalid indices); penalize uncited factual "
    "claims or citing wrong/out-of-range chunk numbers."
)


class _SingleSideJudgeOutput(BaseModel):
    """Evidence-first structured judge schema (reasoning precedes numeric scores)."""

    is_abstention: bool = False
    unsupported_claims: list[str] = Field(default_factory=list)
    notes: str = ""
    faithfulness: float = Field(ge=0.0, le=1.0)
    answer_relevancy: float = Field(ge=0.0, le=1.0)
    citation_accuracy: float = Field(ge=0.0, le=1.0)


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


def format_retrieved_passages(chunks: Sequence[RetrievedChunk]) -> str:
    """Format retrieved chunks identically to the Arena generator prompt (context parity)."""
    if not chunks:
        return "(No matching passages were retrieved from the document.)"

    formatted_passages: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        meta_parts: list[str] = []
        if chunk.page_number is not None:
            meta_parts.append(f"Page {chunk.page_number}")
        if chunk.section_path:
            meta_parts.append(f"Section {chunk.section_path}")
        meta_label = " | ".join(meta_parts) if meta_parts else "Excerpt"

        content = chunk.content
        if len(content) > _MAX_CHUNK_CHARS:
            content = content[: _MAX_CHUNK_CHARS - 3].rstrip() + "..."
        formatted_passages.append(f"[{idx}] ({meta_label})\n{content}")

    return "\n\n".join(formatted_passages)


def _build_single_side_prompt(
    *,
    side: ArenaSide,
    query: str,
    chunks: Sequence[RetrievedChunk],
    response: str,
    check: CitationCheckResult,
) -> str:
    passages_block = format_retrieved_passages(chunks)
    return (
        f"Query:\n{query}\n\n"
        f"Retrieved Context Passages (Side {side.upper()}):\n{passages_block}\n\n"
        f"Assistant Response (Side {side.upper()}, citation audit: "
        f"valid={check.valid_indices}, invalid={check.invalid_indices}, "
        f"syntax_accuracy={check.syntax_accuracy}):\n{response.strip()}"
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


def _composite_score(score: SideEvalScore) -> float:
    return (
        0.45 * score.faithfulness + 0.35 * score.answer_relevancy + 0.20 * score.citation_accuracy
    )


class ArenaEvaluator:
    """Runs programmatic citation checks + parallel single-side LLM-as-a-Judge grading."""

    def __init__(
        self,
        *,
        llm_provider: LLMProvider | None = None,
        providers: Mapping[str, LLMProvider] | None = None,
        judge_model: str = "gemini-3.5-flash-lite",
        timeout_seconds: float = 12.0,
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
        response: str,
        error: str | None,
        check: CitationCheckResult,
        provider: LLMProvider | None,
        judge_model: str,
    ) -> tuple[SideEvalScore, bool]:
        if error is not None or not response.strip():
            return (
                _fallback_side_score(response=response, error=error, citation_check=check),
                False,
            )

        if provider is None:
            return (
                _fallback_side_score(response=response, error=error, citation_check=check),
                True,
            )

        prompt = _build_single_side_prompt(
            side=side,
            query=query,
            chunks=chunks,
            response=response,
            check=check,
        )
        try:
            async with asyncio.timeout(self._timeout_seconds):
                result = await provider.generate_structured(
                    prompt=prompt,
                    system_prompt=_SINGLE_SIDE_JUDGE_PROMPT,
                    response_model=_SingleSideJudgeOutput,
                    model=judge_model,
                    temperature=0.0,
                )
            parsed = result.parsed
        except (TimeoutError, LLMProviderError, MissingLLMApiKeyError, ValueError) as exc:
            self._logger.warning(
                "arena_judge_side_fallback",
                side=side,
                judge_model=judge_model,
                error=str(exc),
            )
            return (
                _fallback_side_score(response=response, error=error, citation_check=check),
                True,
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
            is_abstention=parsed.is_abstention,
        )
        return score, False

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
        judge_model: str | None = None,
    ) -> ArenaEvalResult:
        """Audit inline citations and grade Side A and Side B independently in parallel."""
        _ = mode
        started = time.perf_counter()
        active_judge_model = judge_model or self._judge_model
        provider = self._resolve_provider(active_judge_model)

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
                judge_model=active_judge_model,
                eval_ms=elapsed_ms,
                used_fallback=True,
            )

        async with asyncio.TaskGroup() as tg:
            task_a = tg.create_task(
                self._evaluate_side(
                    side="a",
                    query=query,
                    chunks=chunks_a,
                    response=response_a,
                    error=error_a,
                    check=check_a,
                    provider=provider,
                    judge_model=active_judge_model,
                )
            )
            task_b = tg.create_task(
                self._evaluate_side(
                    side="b",
                    query=query,
                    chunks=chunks_b,
                    response=response_b,
                    error=error_b,
                    check=check_b,
                    provider=provider,
                    judge_model=active_judge_model,
                )
            )

        score_a, llm_fallback_a = task_a.result()
        score_b, llm_fallback_b = task_b.result()

        used_fallback = llm_fallback_a or llm_fallback_b
        winner, reasoning = self._derive_verdict(
            a_failed=a_failed,
            b_failed=b_failed,
            score_a=score_a,
            score_b=score_b,
            used_fallback=used_fallback,
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return ArenaEvalResult(
            side_a=score_a,
            side_b=score_b,
            winner=winner,
            reasoning=reasoning,
            judge_model=active_judge_model,
            eval_ms=elapsed_ms,
            used_fallback=used_fallback,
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
        is_abstention: bool = False,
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
        if check.invalid_indices or (
            not is_abstention and num_chunks > 0 and not check.has_citations
        ):
            norm_citation = min(norm_citation, check.syntax_accuracy)

        return SideEvalScore(
            faithfulness=_clamp01(faithfulness),
            answer_relevancy=_clamp01(relevancy),
            citation_accuracy=norm_citation,
            notes=notes.strip(),
            citation_check=check,
        )

    @staticmethod
    def _derive_verdict(
        *,
        a_failed: bool,
        b_failed: bool,
        score_a: SideEvalScore,
        score_b: SideEvalScore,
        used_fallback: bool,
    ) -> tuple[Literal["a", "b", "tie"], str]:
        if a_failed and not b_failed:
            return "b", "Side B won because Side A failed to generate a response."
        if b_failed and not a_failed:
            return "a", "Side A won because Side B failed to generate a response."

        comp_a = _composite_score(score_a)
        comp_b = _composite_score(score_b)
        prefix = "Programmatic fallback: " if used_fallback else ""

        if abs(comp_a - comp_b) < _TIE_EPSILON:
            return (
                "tie",
                f"{prefix}Both sides scored comparably on faithfulness, relevancy, and citations.",
            )

        winner: Literal["a", "b"] = "a" if comp_a > comp_b else "b"
        win_score = score_a if winner == "a" else score_b
        lose_score = score_b if winner == "a" else score_a
        label = "Side A" if winner == "a" else "Side B"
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
