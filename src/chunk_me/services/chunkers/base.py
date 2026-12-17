"""Shared chunker protocol, token counting, page resolution, and draft dataclass."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Literal, Protocol, runtime_checkable

import tiktoken

from chunk_me.schemas.documents import PageSpan

ChunkLevel = Literal["standard", "parent", "child"]
DEFAULT_SEPARATORS: tuple[str, ...] = ("\n\n", "\n", ". ", " ", "")


@lru_cache(maxsize=1)
def get_token_encoding() -> tiktoken.Encoding:
    """Return the cached ``cl100k_base`` tiktoken encoding for deterministic counts."""
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    """Count BPE tokens deterministically using ``cl100k_base``."""
    if not text:
        return 0
    return len(get_token_encoding().encode(text, disallowed_special=()))


def resolve_page_number(start_char: int, page_map: Sequence[PageSpan]) -> int | None:
    """Map a character offset in ``Document.raw_text`` back to its 1-based PDF page."""
    if not page_map:
        return None
    for span in page_map:
        if start_char < span.start_char:
            return span.page_number
        if span.start_char <= start_char < span.end_char:
            return span.page_number
    return page_map[-1].page_number


@dataclass(frozen=True, slots=True)
class ChunkDraft:
    """In-memory chunk produced by a splitter prior to embedding and DB persistence."""

    chunk_index: int
    content: str
    token_count: int
    chunk_level: ChunkLevel = "standard"
    parent_temp_index: int | None = None
    page_number: int | None = None
    section_path: str | None = None
    start_char: int = 0
    end_char: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


class Chunker(Protocol):
    """Protocol implemented by all polymorphic document chunking strategies."""

    async def chunk(
        self,
        text: str,
        *,
        page_map: Sequence[PageSpan] = (),
    ) -> list[ChunkDraft]:
        """Split ``text`` into ordered ``ChunkDraft`` items."""
        ...


@runtime_checkable
class ContextAwareChunker(Chunker, Protocol):
    """Optional protocol for chunkers that preserve hierarchical context across slices."""

    async def chunk_with_context(
        self,
        text: str,
        *,
        preceding_text: str,
        page_map: Sequence[PageSpan] = (),
    ) -> list[ChunkDraft]:
        """Split ``text`` while inheriting section context from ``preceding_text``."""
        ...
