"""Programmatic citation auditing and fallback scoring helpers for Arena evaluation."""

import re

from chunk_me.schemas.evals import CitationCheckResult, SideEvalScore

_CODE_SEGMENT_RE = re.compile(r"```[\s\S]*?```|`[^`\n]+`")
_CITATION_GROUP_RE = re.compile(r"(?<!!)\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\](?!\(|:)")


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
