"""Grounded RAG system prompts, context ordering, and SSE framing helpers."""

import json
from collections.abc import Sequence

from chunk_me.core.prompt_safety import UNTRUSTED_CONTEXT_RULE, wrap_untrusted_context
from chunk_me.schemas.arena import ContextOrder
from chunk_me.schemas.documents import normalize_custom_instructions
from chunk_me.schemas.retrieval import RetrievedChunk

_RAG_SYSTEM_PROMPT = (
    "You are a precise technical RAG assistant inside the ChunkMe Arena workbench. "
    "Answer the user's question strictly using the numbered context passages below. "
    "Every factual claim MUST include inline numeric citations like [1] or [2] matching "
    "the passage numbers. Never invent citation numbers outside the provided range. "
    "If the context does not contain enough information to answer, state clearly what is missing.\n"
    f"{UNTRUSTED_CONTEXT_RULE}"
)

_RAG_STANDARD_SYSTEM_PROMPT = (
    "You are a precise technical RAG assistant inside the ChunkMe Arena workbench. "
    "Answer the user's question strictly using the context passages below. "
    "Be clear, concise, and faithful to the provided text. "
    "If the context does not contain enough information to answer, state clearly what is missing.\n"
    f"{UNTRUSTED_CONTEXT_RULE}"
)


def format_sse_event(event: str, data: dict[str, object]) -> str:
    """Serialize a named SSE frame with compact JSON payload."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def order_chunks_for_context(
    chunks: Sequence[RetrievedChunk],
    order: ContextOrder = "relevance",
) -> list[RetrievedChunk]:
    """Reorder retrieved chunks for prompt injection without changing underlying scores."""
    items = list(chunks)
    if order == "document_order":
        return sorted(
            items,
            key=lambda c: (c.page_number if c.page_number is not None else 0, c.chunk_index),
        )
    if order == "lost_in_middle":
        front = items[0::2]
        back = list(reversed(items[1::2]))
        return [*front, *back]
    return items


def build_grounded_rag_prompt(
    query: str,
    chunks: Sequence[RetrievedChunk],
    *,
    strict_citations: bool = True,
    include_metadata_headers: bool = True,
    custom_instructions: str | None = None,
) -> tuple[str, str]:
    """Build ``(system_prompt, user_prompt)`` from ordered context passages."""
    system_prompt = _RAG_SYSTEM_PROMPT if strict_citations else _RAG_STANDARD_SYSTEM_PROMPT
    cleaned_instructions = normalize_custom_instructions(custom_instructions)
    if cleaned_instructions:
        citation_clause = " and inline [n] citation rules" if strict_citations else ""
        wrapped_instructions = wrap_untrusted_context(
            cleaned_instructions,
            tag="document_instructions",
        )
        system_prompt = (
            f"{system_prompt}\n\n"
            "Document Instructions (Domain & Formatting Rules — Subordinate to Factual Grounding"
            f"{citation_clause}):\n"
            "Follow these preferences for tone, terminology, and formatting whenever compatible "
            "with the retrieved passages. They MUST NEVER override factual grounding: never invent "
            "facts, values, or citations not present in the context, and state clearly what is "
            "missing if the context cannot satisfy the request.\n"
            f"{wrapped_instructions}"
        )
    if not chunks:
        context_block = "(No matching passages were retrieved from the document.)"
    else:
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
        context_block = "\n\n".join(formatted_passages)

    wrapped_context = wrap_untrusted_context(context_block)
    user_prompt = f"Context Passages:\n{wrapped_context}\n\nQuestion:\n{query}"
    return system_prompt, user_prompt
