"""Two-tier parent-child hierarchical chunker."""

from collections.abc import Sequence

from chunk_me.schemas.chunking import ParentChildConfig
from chunk_me.schemas.documents import PageSpan
from chunk_me.services.chunkers.base import (
    DEFAULT_SEPARATORS,
    ChunkDraft,
    count_tokens,
    resolve_page_number,
)
from chunk_me.services.chunkers.recursive import split_text_recursive_with_offsets


class ParentChildChunker:
    """Produces coarse parent chunks (unembedded) and fine child chunks (embedded)."""

    def __init__(self, config: ParentChildConfig) -> None:
        self._config = config

    async def chunk(
        self,
        text: str,
        *,
        page_map: Sequence[PageSpan] = (),
    ) -> list[ChunkDraft]:
        """Split ``text`` into parent drafts followed by linked child drafts."""
        parent_spans = split_text_recursive_with_offsets(
            text,
            chunk_size=self._config.parent_chunk_size,
            chunk_overlap=self._config.parent_overlap,
            separators=DEFAULT_SEPARATORS,
        )
        if not parent_spans:
            return []

        parents: list[ChunkDraft] = []
        children: list[ChunkDraft] = []

        for parent_idx, (parent_text, p_start, p_end) in enumerate(parent_spans):
            parents.append(
                ChunkDraft(
                    chunk_index=parent_idx,
                    content=parent_text,
                    token_count=count_tokens(parent_text),
                    chunk_level="parent",
                    parent_temp_index=None,
                    page_number=resolve_page_number(p_start, page_map),
                    start_char=p_start,
                    end_char=p_end,
                )
            )
            child_spans = split_text_recursive_with_offsets(
                parent_text,
                chunk_size=self._config.child_chunk_size,
                chunk_overlap=self._config.child_overlap,
                separators=DEFAULT_SEPARATORS,
                base_offset=p_start,
            )
            for child_text, c_start, c_end in child_spans:
                children.append(
                    ChunkDraft(
                        chunk_index=len(parent_spans) + len(children),
                        content=child_text,
                        token_count=count_tokens(child_text),
                        chunk_level="child",
                        parent_temp_index=parent_idx,
                        page_number=resolve_page_number(c_start, page_map),
                        start_char=c_start,
                        end_char=c_end,
                    )
                )

        return [*parents, *children]
