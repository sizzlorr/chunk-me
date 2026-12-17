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


def _update_fence_state(
    stripped_line: str,
    fence_char: str | None,
    fence_len: int,
) -> tuple[str | None, int, bool]:
    match = _FENCE_RE.match(stripped_line)
    if not match:
        return fence_char, fence_len, False
    marker = match.group(1)
    if fence_char is None:
        return marker[0], len(marker), True
    if marker[0] == fence_char and len(marker) >= fence_len:
        return None, 0, True
    return fence_char, fence_len, True


class MarkdownHeaderChunker:
    """Splits Markdown by configured ATX headers while tracking hierarchical section paths."""

    def __init__(self, config: MarkdownConfig) -> None:
        self._config = config
        self._target_headers = frozenset(config.headers_to_split_on)

    def _active_header_stack(self, text: str) -> list[tuple[int, str]]:
        header_stack: list[tuple[int, str]] = []
        fence_char: str | None = None
        fence_len = 0
        for raw_line in text.splitlines():
            fence_char, fence_len, is_fence_line = _update_fence_state(
                raw_line, fence_char, fence_len
            )
            if is_fence_line or fence_char is not None:
                continue
            h_match = _ATX_HEADER_RE.match(raw_line)
            if h_match and h_match.group(1) in self._target_headers:
                level = len(h_match.group(1))
                title = h_match.group(2).strip()
                while header_stack and header_stack[-1][0] >= level:
                    header_stack.pop()
                header_stack.append((level, title))
        return header_stack

    async def chunk_with_context(
        self,
        text: str,
        *,
        preceding_text: str,
        page_map: Sequence[PageSpan] = (),
    ) -> list[ChunkDraft]:
        """Split ``text`` while preserving the active ATX header stack from ``preceding_text``."""
        initial_stack = self._active_header_stack(preceding_text) if preceding_text else []
        return await self.chunk(
            text,
            page_map=page_map,
            initial_header_stack=initial_stack,
        )

    async def chunk(
        self,
        text: str,
        *,
        page_map: Sequence[PageSpan] = (),
        initial_header_stack: Sequence[tuple[int, str]] = (),
    ) -> list[ChunkDraft]:
        """Split ``text`` into header-scoped chunks capped by ``max_chunk_size``."""
        if not text.strip():
            return []

        lines = text.splitlines(keepends=True)
        sections: list[tuple[str | None, int, int]] = []
        header_stack: list[tuple[int, str]] = list(initial_header_stack)

        current_section_path: str | None = (
            " > ".join(item[1] for item in header_stack) if header_stack else None
        )
        section_start: int | None = None
        section_has_body = False
        pending_header_lines: list[tuple[int, int]] = []
        offset = 0
        fence_char: str | None = None
        fence_len = 0

        for line in lines:
            line_start = offset
            line_end = offset + len(line)
            offset = line_end
            stripped_line = line.rstrip("\r\n")

            fence_char, fence_len, is_fence_line = _update_fence_state(
                stripped_line, fence_char, fence_len
            )
            header_match = (
                _ATX_HEADER_RE.match(stripped_line)
                if not is_fence_line and fence_char is None
                else None
            )
            if header_match and header_match.group(1) in self._target_headers:
                if section_start is not None and line_start > section_start and section_has_body:
                    sections.append((current_section_path, section_start, line_start))

                level = len(header_match.group(1))
                title = header_match.group(2).strip()
                while header_stack and header_stack[-1][0] >= level:
                    header_stack.pop()
                header_stack.append((level, title))
                current_section_path = " > ".join(item[1] for item in header_stack)

                if section_has_body:
                    section_has_body = False
                    pending_header_lines = [(level, line_start)]
                    section_start = line_end if self._config.strip_headers else line_start
                else:
                    # Merge parent header lines forward so empty headers never form orphan chunks.
                    while pending_header_lines and pending_header_lines[-1][0] >= level:
                        pending_header_lines.pop()
                    pending_header_lines.append((level, line_start))
                    section_start = (
                        line_end if self._config.strip_headers else pending_header_lines[0][1]
                    )
                continue

            if stripped_line.strip():
                section_has_body = True
                if section_start is None:
                    section_start = line_start

        if section_start is not None and offset > section_start and section_has_body:
            sections.append((current_section_path, section_start, offset))

        drafts: list[ChunkDraft] = []
        base_overlap = (
            self._config.chunk_overlap
            if self._config.chunk_overlap is not None
            else min(64, self._config.max_chunk_size // 8)
        )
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
                prefix = (
                    f"[{section_path}]\n"
                    if (
                        self._config.repeat_section_header
                        and section_path
                        and not self._config.strip_headers
                    )
                    else ""
                )
                prefix_tokens = count_tokens(prefix) if prefix else 0
                if prefix_tokens >= self._config.max_chunk_size // 2:
                    prefix = ""
                    prefix_tokens = 0
                effective_chunk_size = self._config.max_chunk_size - prefix_tokens
                effective_overlap = min(base_overlap, max(0, effective_chunk_size - 1))

                sub_spans = split_text_recursive_with_offsets(
                    stripped_section,
                    chunk_size=effective_chunk_size,
                    chunk_overlap=effective_overlap,
                    separators=DEFAULT_SEPARATORS,
                    base_offset=adj_start,
                )
                for sub_index, (sub_text, sub_start, sub_end) in enumerate(sub_spans):
                    content = f"{prefix}{sub_text}" if (sub_index > 0 and prefix) else sub_text
                    drafts.append(
                        ChunkDraft(
                            chunk_index=len(drafts),
                            content=content,
                            token_count=count_tokens(content),
                            chunk_level="standard",
                            page_number=resolve_page_number(sub_start, page_map),
                            section_path=section_path,
                            start_char=sub_start,
                            end_char=sub_end,
                        )
                    )

        return drafts
