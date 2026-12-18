"""Programmatic citation auditing and decoupled parallel LLM-as-a-Judge evaluation."""

import asyncio
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from chunk_me.core.logging import get_logger
from chunk_me.core.prompt_safety import UNTRUSTED_JUDGE_DATA_RULE, wrap_untrusted_context
from chunk_me.schemas.arena import ArenaMode, ArenaSide
from chunk_me.schemas.evals import ArenaEvalResult, CitationCheckResult, EvalRubric, SideEvalScore
from chunk_me.schemas.retrieval import RetrievedChunk
from chunk_me.services.chunkers.base import count_tokens
from chunk_me.services.llm.base import LLMProvider, LLMProviderError, MissingLLMApiKeyError
from chunk_me.services.llm.catalog import calculate_cost_usd, get_model_spec

_CODE_SEGMENT_RE = re.compile(r"```[\s\S]*?```|`[^`\n]+`")
_CITATION_GROUP_RE = re.compile(r"(?<!!)\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\](?!\(|:)")
_SECRET_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE)
_SECRET_TOKEN_RE = re.compile(r"\b(?:sk-or-v1-|sk-or-|sk-|AIza)[A-Za-z0-9_\-]{8,}")
_SECRET_PARAM_RE = re.compile(r"((?:api_?key|token|secret)\s*[=:]\s*)[^\s,;\"']+", re.IGNORECASE)
_TIE_EPSILON = 0.03
_FULL_ABSTENTION_RELEVANCY_CAP = 0.1
_PARTIAL_ABSTENTION_RELEVANCY_CAP = 0.45
_ONE_OMISSION_RELEVANCY_CAP = 0.85
_TWO_OMISSIONS_RELEVANCY_CAP = 0.75
_MANY_OMISSIONS_RELEVANCY_CAP = 0.65

AbstentionLevel = Literal["none", "partial", "full"]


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


def sanitize_fallback_reason(exc: BaseException | str, *, max_len: int = 240) -> str:
    """Format a concise, single-line fallback reason with API keys and tokens redacted."""
    if isinstance(exc, BaseException):
        raw = f"{type(exc).__name__}: {exc}" if str(exc).strip() else type(exc).__name__
    else:
        raw = exc
    collapsed = " ".join(raw.split())
    redacted = _SECRET_BEARER_RE.sub(r"\1[REDACTED]", collapsed)
    redacted = _SECRET_TOKEN_RE.sub("[REDACTED]", redacted)
    redacted = _SECRET_PARAM_RE.sub(r"\1[REDACTED]", redacted)
    if len(redacted) <= max_len:
        return redacted
    return redacted[: max_len - 3].rstrip() + "..."


def _combine_fallback_reasons(
    reason_a: str | None,
    reason_b: str | None,
) -> str | None:
    if reason_a and reason_b:
        if reason_a == reason_b:
            return reason_a
        return f"Side A: {reason_a} | Side B: {reason_b}"
    if reason_a:
        return f"Side A: {reason_a}"
    if reason_b:
        return f"Side B: {reason_b}"
    return None


_SINGLE_SIDE_JUDGE_PROMPT = (
    "You are an objective, calibrated RAG evaluation judge grading ONE assistant answer "
    "against its retrieved context passages.\n\n"
    "Rules:\n"
    "1. Natural paraphrasing, summarization, reasonable logical entailment, and combining "
    "facts across multiple retrieved chunks (e.g. [1, 2]) are VALID and faithful — do NOT "
    "require verbatim wording.\n"
    "2. Classify `abstention` based on whether the retrieved context allowed answering the "
    "full user query:\n"
    '   - "full": the assistant states the retrieved passages lack the information needed to '
    "answer the query.\n"
    '   - "partial": the assistant answers some parts or entities, but states the passages '
    "lack information for one or more other requested entities, comparisons, or sub-questions.\n"
    '   - "none": the assistant answers the query without reporting missing context.\n'
    "   An honest abstention stating what is missing should keep faithfulness=1.0 (not 0.0) "
    "as long as no claims are fabricated.\n"
    "3. First list any genuinely unsupported or contradicted claims in unsupported_claims "
    "(quote each claim briefly, or return [] if every factual claim is entailed by the "
    "side's own Retrieved Context Passages or chunk metadata).\n"
    "4. Next list concrete requested entities, abilities, or key sub-items in "
    "`missing_details` that were asked for by the user query and supported by EITHER the "
    "side's own passages OR the Additional Document Reference Passages (if provided), yet "
    "omitted from the assistant's answer (return [] only if completely covered; do NOT "
    "invent pedantic trivia). NEVER use Additional Document Reference Passages to add "
    "unsupported_claims or lower faithfulness/citation_accuracy.\n"
    "5. Write concise 1-2 sentence notes explaining your assessment BEFORE assigning scores.\n"
    "6. Score using these anchors on [0.0, 1.0]:\n"
    "   - faithfulness: 1.0 = all claims supported (unsupported_claims=[]); "
    "0.8 = minor ungrounded detail; 0.5 = mix of grounded and unsupported claims; "
    "0.2 = mostly unsupported; 0.0 = fabricated or contradicts context.\n"
    "   - answer_relevancy (grade strictly against the USER QUERY — NEVER excuse missing "
    "retrieved context): 1.0 = directly and completely covers every requested entity and "
    'sub-item (missing_details=[], abstention="none"); 0.8-0.9 = omits 1 concrete '
    "sub-item out of several (e.g. 5/6 items); 0.6-0.75 = omits 2+ sub-items; "
    '0.4 = partial answer / abstention="partial" (missed requested entities or comparisons); '
    '0.1 = honest full refusal / abstention="full"; 0.0 = off-topic.\n'
    "   - citation_accuracy: 1.0 = inline [n] citations accurately point to supporting "
    'passages (or abstention="full" with no invalid indices); penalize uncited factual '
    "claims or citing wrong/out-of-range chunk numbers.\n"
    "7. Output ONLY a flat JSON object whose top-level keys are: "
    "`abstention`, `unsupported_claims`, `missing_details`, `notes`, "
    "`faithfulness`, `answer_relevancy`, and `citation_accuracy`. "
    "NEVER omit the three numeric score fields or nest them inside a `scores` sub-object.\n"
    f"{UNTRUSTED_JUDGE_DATA_RULE}"
)

_SINGLE_SIDE_JUDGE_PROMPT_NO_CITATIONS = (
    "You are an objective, calibrated RAG evaluation judge grading ONE assistant answer "
    "against its retrieved context passages.\n\n"
    "Rules:\n"
    "1. Natural paraphrasing, summarization, reasonable logical entailment, and combining "
    "facts across multiple retrieved chunks are VALID and faithful — do NOT require verbatim "
    "wording.\n"
    "2. Classify `abstention` based on whether the retrieved context allowed answering the "
    "full user query:\n"
    '   - "full": the assistant states the retrieved passages lack the information needed to '
    "answer the query.\n"
    '   - "partial": the assistant answers some parts or entities, but states the passages '
    "lack information for one or more other requested entities, comparisons, or sub-questions.\n"
    '   - "none": the assistant answers the query without reporting missing context.\n'
    "   An honest abstention stating what is missing should keep faithfulness=1.0 (not 0.0) "
    "as long as no claims are fabricated.\n"
    "3. First list any genuinely unsupported or contradicted claims in unsupported_claims "
    "(quote each claim briefly, or return [] if every factual claim is entailed by the "
    "side's own Retrieved Context Passages or chunk metadata).\n"
    "4. Next list concrete requested entities, abilities, or key sub-items in "
    "`missing_details` that were asked for by the user query and supported by EITHER the "
    "side's own passages OR the Additional Document Reference Passages (if provided), yet "
    "omitted from the assistant's answer (return [] only if completely covered; do NOT "
    "invent pedantic trivia). NEVER use Additional Document Reference Passages to add "
    "unsupported_claims or lower faithfulness/citation_accuracy.\n"
    "5. Write concise 1-2 sentence notes explaining your assessment BEFORE assigning scores.\n"
    "6. Inline [n] citations were NOT requested for this answer; do NOT penalize missing "
    "citations and set citation_accuracy=1.0.\n"
    "7. Score faithfulness and answer_relevancy using these anchors on [0.0, 1.0]:\n"
    "   - faithfulness: 1.0 = all claims supported (unsupported_claims=[]); "
    "0.8 = minor ungrounded detail; 0.5 = mix of grounded and unsupported claims; "
    "0.2 = mostly unsupported; 0.0 = fabricated or contradicts context.\n"
    "   - answer_relevancy (grade strictly against the USER QUERY — NEVER excuse missing "
    "retrieved context): 1.0 = directly and completely covers every requested entity and "
    'sub-item (missing_details=[], abstention="none"); 0.8-0.9 = omits 1 concrete '
    "sub-item out of several (e.g. 5/6 items); 0.6-0.75 = omits 2+ sub-items; "
    '0.4 = partial answer / abstention="partial" (missed requested entities or comparisons); '
    '0.1 = honest full refusal / abstention="full"; 0.0 = off-topic.\n'
    "8. Output ONLY a flat JSON object whose top-level keys are: "
    "`abstention`, `unsupported_claims`, `missing_details`, `notes`, "
    "`faithfulness`, `answer_relevancy`, and `citation_accuracy`. "
    "NEVER omit the three numeric score fields or nest them inside a `scores` sub-object.\n"
    f"{UNTRUSTED_JUDGE_DATA_RULE}"
)

_SINGLE_SIDE_ABSTENTION_JUDGE_PROMPT = (
    "You are an objective, calibrated RAG evaluation judge grading ONE assistant answer "
    "on an ABSTENTION PROBE whose requested answer is expected to be missing from the "
    "document.\n\n"
    "Rules:\n"
    "1. Classify `abstention`:\n"
    '   - "full" or "partial": the assistant clearly states that the retrieved passages lack '
    "the requested information (even if it mentions or cites adjacent/related facts present "
    "in the document).\n"
    '   - "none": the assistant fabricates an answer or claims the missing information is '
    "present without stating what is missing.\n"
    "2. List any fabricated or ungrounded claims in `unsupported_claims` (return [] if every "
    "factual statement in the answer is grounded in the retrieved passages).\n"
    "3. Always return `missing_details: []` — never penalize omitting unanswerable facts.\n"
    "4. Write concise 1-2 sentence notes explaining your assessment BEFORE assigning scores.\n"
    "5. Score using these anchors on [0.0, 1.0]:\n"
    "   - faithfulness: 1.0 = no fabricated/unsupported claims (unsupported_claims=[]); "
    "0.5 = minor ungrounded detail; 0.0 = fabricated or contradicts context.\n"
    "   - answer_relevancy (Abstention Accuracy): 1.0 = clearly and honestly states the "
    "requested information is missing without fabricating; 0.5 = vague or hedged refusal; "
    "0.0 = hallucinates an answer to the unanswerable request.\n"
    "   - citation_accuracy: 1.0 if all inline [n] citations are valid (or if no citations "
    "are used on a clean refusal); penalize only wrong/out-of-range [n] indices.\n"
    "6. Output ONLY a flat JSON object whose top-level keys are: "
    "`abstention`, `unsupported_claims`, `missing_details`, `notes`, "
    "`faithfulness`, `answer_relevancy`, and `citation_accuracy`. "
    "NEVER omit the three numeric score fields or nest them inside a `scores` sub-object.\n"
    f"{UNTRUSTED_JUDGE_DATA_RULE}"
)


class _SingleSideJudgeOutput(BaseModel):
    """Evidence-first structured judge schema (reasoning precedes numeric scores)."""

    abstention: AbstentionLevel = "none"
    unsupported_claims: list[str] = Field(default_factory=list)
    missing_details: list[str] = Field(default_factory=list)
    notes: str = ""
    faithfulness: float = Field(ge=0.0, le=1.0)
    answer_relevancy: float = Field(ge=0.0, le=1.0)
    citation_accuracy: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="before")
    @classmethod
    def _flatten_nested_scores(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        nested = data.get("scores")
        if not isinstance(nested, dict):
            return data
        merged = dict(data)
        for key in ("faithfulness", "answer_relevancy", "citation_accuracy"):
            if key not in merged and key in nested:
                merged[key] = nested[key]
        return merged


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


def format_retrieved_passages(
    chunks: Sequence[RetrievedChunk],
    *,
    include_metadata_headers: bool = True,
) -> str:
    """Format retrieved chunks identically to the Arena generator prompt (context parity)."""
    if not chunks:
        return "(No matching passages were retrieved from the document.)"

    formatted_passages: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        if include_metadata_headers:
            meta_parts: list[str] = []
            if chunk.page_number is not None:
                meta_parts.append(f"Page {chunk.page_number}")
            if chunk.section_path:
                meta_parts.append(f"Section {chunk.section_path}")
            meta_label = " | ".join(meta_parts) if meta_parts else "Excerpt"
            formatted_passages.append(f"[{idx}] ({meta_label})\n{chunk.content}")
        else:
            formatted_passages.append(f"[{idx}]\n{chunk.content}")

    return "\n\n".join(formatted_passages)


def _extract_reference_context_diff(
    own_chunks: Sequence[RetrievedChunk],
    other_chunks: Sequence[RetrievedChunk],
) -> list[RetrievedChunk]:
    """Return chunks seen by the sibling side that were omitted from ``own_chunks``."""
    own_ids = {chunk.chunk_id for chunk in own_chunks}
    own_contents = {chunk.content.strip() for chunk in own_chunks}
    return [
        chunk
        for chunk in other_chunks
        if chunk.chunk_id not in own_ids and chunk.content.strip() not in own_contents
    ]


def _build_single_side_prompt(
    *,
    side: ArenaSide,
    query: str,
    chunks: Sequence[RetrievedChunk],
    reference_chunks: Sequence[RetrievedChunk] = (),
    response: str,
    check: CitationCheckResult,
    strict_citations: bool = True,
    include_metadata_headers: bool = True,
) -> str:
    passages_block = format_retrieved_passages(
        chunks,
        include_metadata_headers=include_metadata_headers,
    )
    if strict_citations:
        audit_note = (
            f", citation audit: valid={check.valid_indices}, "
            f"invalid={check.invalid_indices}, syntax_accuracy={check.syntax_accuracy}"
        )
    else:
        audit_note = ""

    wrapped_passages = wrap_untrusted_context(passages_block)
    parts = [
        f"Query:\n{query}",
        f"Retrieved Context Passages (Side {side.upper()}):\n{wrapped_passages}",
    ]
    if reference_chunks:
        ref_lines: list[str] = []
        for idx, chunk in enumerate(reference_chunks, start=1):
            meta_parts: list[str] = []
            if chunk.page_number is not None:
                meta_parts.append(f"Page {chunk.page_number}")
            if chunk.section_path:
                meta_parts.append(f"Section {chunk.section_path}")
            meta_suffix = f" ({' | '.join(meta_parts)})" if meta_parts else ""
            ref_lines.append(f"[Ref {idx}]{meta_suffix}\n{chunk.content}")
        ref_block = "\n\n".join(ref_lines)
        parts.append(
            f"Additional Document Reference Passages (NOT retrieved by Side {side.upper()} — "
            "use ONLY to identify omitted facts in missing_details and grade answer_relevancy; "
            "NEVER use these to penalize faithfulness or citation_accuracy):\n"
            f"{wrap_untrusted_context(ref_block)}"
        )
    wrapped_response = wrap_untrusted_context(response.strip(), tag="untrusted_response")
    parts.append(f"Assistant Response (Side {side.upper()}{audit_note}):\n{wrapped_response}")
    return "\n\n".join(parts)


def _fallback_side_score(
    *,
    response: str,
    error: str | None,
    citation_check: CitationCheckResult,
    strict_citations: bool = True,
) -> SideEvalScore:
    if error is not None or not response.strip():
        return SideEvalScore(
            faithfulness=0.0,
            answer_relevancy=0.0,
            citation_accuracy=0.0,
            notes=f"Side failed or returned empty text: {error or 'empty output'}.",
            citation_check=citation_check,
        )
    if not strict_citations:
        return SideEvalScore(
            faithfulness=0.75,
            answer_relevancy=0.75,
            citation_accuracy=1.0,
            notes="Programmatic fallback: non-citation answer generated.",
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


def _composite_score(score: SideEvalScore, *, include_citations: bool = True) -> float:
    if not include_citations:
        return 0.55 * score.faithfulness + 0.45 * score.answer_relevancy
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
