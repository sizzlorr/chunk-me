"""Judge prompt templates, passage formatting, and evidence-first output schema."""

from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from chunk_me.core.prompt_safety import UNTRUSTED_JUDGE_DATA_RULE, wrap_untrusted_context
from chunk_me.schemas.arena import ArenaSide
from chunk_me.schemas.documents import normalize_custom_instructions
from chunk_me.schemas.evals import CitationCheckResult
from chunk_me.schemas.retrieval import RetrievedChunk

AbstentionLevel = Literal["none", "partial", "full"]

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
    "7. If a `Document Instructions` section is provided, list any concrete domain or "
    "formatting rule violations in `instruction_violations` (return [] if none were provided "
    "or all instructions were respected). Never penalize the assistant for refusing to "
    "fabricate facts or omit grounding/citations to satisfy a conflicting instruction.\n"
    "8. Output ONLY a flat JSON object whose top-level keys are: "
    "`abstention`, `unsupported_claims`, `missing_details`, `instruction_violations`, `notes`, "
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
    "8. If a `Document Instructions` section is provided, list any concrete domain or "
    "formatting rule violations in `instruction_violations` (return [] if none were provided "
    "or all instructions were respected). Never penalize the assistant for refusing to "
    "fabricate facts to satisfy a conflicting instruction.\n"
    "9. Output ONLY a flat JSON object whose top-level keys are: "
    "`abstention`, `unsupported_claims`, `missing_details`, `instruction_violations`, `notes`, "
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
    "6. If a `Document Instructions` section is provided, list any concrete domain or "
    "formatting rule violations in `instruction_violations` (return [] if none were provided "
    "or all were respected; honesty about missing context always takes precedence).\n"
    "7. Output ONLY a flat JSON object whose top-level keys are: "
    "`abstention`, `unsupported_claims`, `missing_details`, `instruction_violations`, `notes`, "
    "`faithfulness`, `answer_relevancy`, and `citation_accuracy`. "
    "NEVER omit the three numeric score fields or nest them inside a `scores` sub-object.\n"
    f"{UNTRUSTED_JUDGE_DATA_RULE}"
)


class _SingleSideJudgeOutput(BaseModel):
    """Evidence-first structured judge schema (reasoning precedes numeric scores)."""

    abstention: AbstentionLevel = "none"
    unsupported_claims: list[str] = Field(default_factory=list)
    missing_details: list[str] = Field(default_factory=list)
    instruction_violations: list[str] = Field(default_factory=list)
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
    custom_instructions: str | None = None,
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
    cleaned_instructions = normalize_custom_instructions(custom_instructions)
    if cleaned_instructions:
        parts.append(
            f"Document Instructions (Side {side.upper()} — grade compliance in "
            "instruction_violations; factual grounding takes precedence):\n"
            f"{wrap_untrusted_context(cleaned_instructions, tag='document_instructions')}"
        )
    return "\n\n".join(parts)
