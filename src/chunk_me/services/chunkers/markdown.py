"""Markdown ATX-header-aware hierarchical chunker."""

import re
from collections.abc import Sequence

from chunk_me.schemas.chunking import MarkdownConfig
from chunk_me.schemas.documents import PageSpan
from chunk_me.services.chunkers.base import (
    DEFAULT_SEPARATORS,
    ChunkDraft,
    count_tokens,
    resolve_page_number,
)
from chunk_me.services.chunkers.recursive import split_text_recursive_with_offsets

_ATX_HEADER_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


class MarkdownHeaderChunker:
    """Splits Markdown by configured ATX headers while tracking hierarchical section paths."""

    def __init__(self, config: MarkdownConfig) -> None:
        self._config = config
        self._target_headers = frozenset(config.headers_to_split_on)

    async def chunk(
        self,
        text: str,
        *,
        page_map: Sequence[PageSpan] = (),
    ) -> list[ChunkDraft]:
        """Split ``text`` into header-scoped chunks capped by ``max_chunk_size``."""
        if not text.strip():
            return []

        lines = text.splitlines(keepends=True)
        sections: list[tuple[str | None, int, int]] = []
        header_stack: list[tuple[int, str]] = []

        current_section_path: str | None = None
        section_start: int | None = None
        offset = 0
        fence_char: str | None = None
        fence_len = 0

        for line in lines:
            line_start = offset
            line_end = offset + len(line)
            offset = line_end
            stripped_line = line.rstrip("\r\n")

            fence_match = _FENCE_RE.match(stripped_line)
            if fence_match:
                marker = fence_match.group(1)
                if fence_char is None:
                    fence_char = marker[0]
                    fence_len = len(marker)
                elif marker[0] == fence_char and len(marker) >= fence_len:
                    fence_char = None
                    fence_len = 0

            header_match = _ATX_HEADER_RE.match(stripped_line) if fence_char is None else None
            if header_match and header_match.group(1) in self._target_headers:
                if section_start is not None and line_start > section_start:
                    sections.append((current_section_path, section_start, line_start))

                level = len(header_match.group(1))
                title = header_match.group(2).strip()
                while header_stack and header_stack[-1][0] >= level:
                    header_stack.pop()
                header_stack.append((level, title))
                current_section_path = " > ".join(item[1] for item in header_stack)
                section_start = line_end if self._config.strip_headers else line_start
                continue

            if section_start is None and stripped_line.strip():
                section_start = line_start

        if section_start is not None and offset > section_start:
            sections.append((current_section_path, section_start, offset))

        drafts: list[ChunkDraft] = []
        for section_path, s_start, s_end in sections:
            raw_section = text[s_start:s_end]
            stripped_section = raw_section.strip()
            if not stripped_section:
                continue

            leading = len(raw_section) - len(raw_section.lstrip())
            adj_start = s_start + leading
            adj_end = adj_start + len(stripped_section)

            if count_tokens(stripped_section) <= self._config.max_chunk_size:
                drafts.append(
                    ChunkDraft(
                        chunk_index=len(drafts),
                        content=stripped_section,
                        token_count=count_tokens(stripped_section),
                        chunk_level="standard",
                        page_number=resolve_page_number(adj_start, page_map),
                        section_path=section_path,
                        start_char=adj_start,
                        end_char=adj_end,
                    )
                )
            else:
                sub_spans = split_text_recursive_with_offsets(
                    stripped_section,
                    chunk_size=self._config.max_chunk_size,
                    chunk_overlap=0,
                    separators=DEFAULT_SEPARATORS,
                    base_offset=adj_start,
                )
                for sub_text, sub_start, sub_end in sub_spans:
                    drafts.append(
                        ChunkDraft(
                            chunk_index=len(drafts),
                            content=sub_text,
                            token_count=count_tokens(sub_text),
                            chunk_level="standard",
                            page_number=resolve_page_number(sub_start, page_map),
                            section_path=section_path,
                            start_char=sub_start,
                            end_char=sub_end,
                        )
                    )

        return drafts
