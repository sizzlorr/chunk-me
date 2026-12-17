"""Pre-chunking dot-leader normalization, page-split table stitching, and KV serialization."""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from chunk_me.schemas.chunking import (
    ChunkingConfig,
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
)
from chunk_me.schemas.documents import PageSpan
from chunk_me.services.chunkers.base import (
    ChunkDraft,
    Chunker,
    count_tokens,
    resolve_page_number,
)

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_ATX_HEADER_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_DOT_LEADER_RUN_RE = re.compile(r"(?:\.[ \t]*){4,}")
_DOT_LEADER_SPAN_RE = re.compile(r"[ \t]*(?:\.[ \t]*){4,}")
_PIPE_SEPARATOR_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")
_TABLE_CAPTION_RE = re.compile(r"^(?:\*\*|__)?Table\s+\d+(?:[.:]\s*|\s+-\s*|\s+)\S", re.IGNORECASE)
_BOLD_CAPTION_RE = re.compile(r"^\s*\*\*([^*\n]{2,140})\*\*\s*$")


@dataclass(frozen=True, slots=True)
class CompressedTableSegment:
    """Normalized Key-Value table block inside ``CompressedDocument.text``."""

    start_char: int
    end_char: int
    caption: str
    header_line: str
    row_lines: list[str]
    raw_table_markdown: str
    section_path: str | None = None


@dataclass(frozen=True, slots=True)
class CompressedDocument:
    """Document text and ``PageSpan`` map after Key-Value table compression."""

    text: str
    page_map: list[PageSpan]
    table_segments: list[CompressedTableSegment]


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


def count_dot_leader_stats(text: str) -> tuple[int, float]:
    """Count lines with PDF dot-leader runs and their character ratio outside code fences."""
    if not text:
        return 0, 0.0

    line_count = 0
    leader_chars = 0
    fence_char: str | None = None
    fence_len = 0

    for raw_line in text.splitlines():
        fence_char, fence_len, is_fence_line = _update_fence_state(raw_line, fence_char, fence_len)
        if is_fence_line or fence_char is not None:
            continue
        matches = list(_DOT_LEADER_RUN_RE.finditer(raw_line))
        if matches:
            line_count += 1
            leader_chars += sum(m.end() - m.start() for m in matches)

    ratio = round(min(1.0, leader_chars / max(1, len(text))), 4)
    return line_count, ratio


def remap_page_spans(
    page_map: Sequence[PageSpan],
    replacements: Sequence[tuple[int, int, int]],
) -> list[PageSpan]:
    """Remap ``PageSpan`` character offsets after sorted non-overlapping replacements."""
    if not page_map:
        return []
    if not replacements:
        return list(page_map)

    def _map_pos(pos: int, *, is_end: bool) -> int:
        delta = 0
        for old_start, old_end, new_len in replacements:
            if old_end <= pos:
                delta += new_len - (old_end - old_start)
                continue
            if old_start <= pos:
                if pos == old_start:
                    return old_start + delta
                return old_start + delta + (new_len if is_end or pos > old_start else 0)
            break
        return max(0, pos + delta)

    remapped: list[PageSpan] = []
    for span in page_map:
        new_start = _map_pos(span.start_char, is_end=False)
        new_end = max(new_start, _map_pos(span.end_char, is_end=True))
        remapped.append(
            PageSpan(
                page_number=span.page_number,
                start_char=new_start,
                end_char=new_end,
            )
        )
    return remapped


def _replace_dot_leaders_in_line(line: str) -> str:
    matches = list(_DOT_LEADER_SPAN_RE.finditer(line))
    if not matches:
        return line

    out: list[str] = []
    cursor = 0
    for match in matches:
        left_chunk = line[cursor : match.start()]
        right_tail = line[match.end() :]
        out.append(left_chunk)
        has_left = bool("".join(out).strip())
        has_right = bool(right_tail.strip())
        if has_left and has_right:
            out.append(" | ")
        elif has_left and not has_right:
            pass
        cursor = match.end()
    out.append(line[cursor:].lstrip(" \t") if matches[-1].end() == cursor else line[cursor:])
    collapsed = "".join(out)
    return re.sub(r"[ \t]*\|[ \t]*", " | ", collapsed).rstrip(" \t")


def normalize_dot_leaders(
    text: str,
    page_map: Sequence[PageSpan] = (),
) -> tuple[str, list[PageSpan]]:
    """Collapse PDF dot-leader runs into `` | `` outside fenced code blocks."""
    if not text:
        return text, list(page_map)

    lines = text.splitlines(keepends=True)
    new_lines: list[str] = []
    replacements: list[tuple[int, int, int]] = []
    offset = 0
    fence_char: str | None = None
    fence_len = 0

    for raw_line in lines:
        line_len = len(raw_line)
        body = raw_line.rstrip("\r\n")
        eol = raw_line[len(body) :]
        fence_char, fence_len, is_fence_line = _update_fence_state(body, fence_char, fence_len)

        if is_fence_line or fence_char is not None or not _DOT_LEADER_RUN_RE.search(body):
            new_lines.append(raw_line)
        else:
            replaced_body = _replace_dot_leaders_in_line(body)
            new_line = f"{replaced_body}{eol}"
            new_lines.append(new_line)
            if len(new_line) != line_len:
                replacements.append((offset, offset + line_len, len(new_line)))
        offset += line_len

    new_text = "".join(new_lines)
    return new_text, remap_page_spans(page_map, replacements)


def _split_pipe_cells(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]
    cells: list[str] = []
    current: list[str] = []
    escaped = False
    for ch in stripped:
        if escaped:
            current.append(ch)
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            current.append(ch)
            continue
        if ch == "|":
            cells.append("".join(current).strip())
            current.clear()
        else:
            current.append(ch)
    cells.append("".join(current).strip())
    return cells


def _is_pipe_row(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped and "|" in stripped and len(_split_pipe_cells(stripped)) >= 2)


@dataclass(slots=True)
class _ParsedPipeTable:
    start_line: int
    end_line: int
    start_char: int
    end_char: int
    headers: list[str]
    rows: list[list[str]]
    raw_markdown: str
    section_path: str | None
    nearest_heading: str | None
    caption: str


def _resolve_table_caption(
    lines_no_eol: Sequence[str],
    table_start_line: int,
    *,
    nearest_heading: str | None,
) -> str:
    checked = 0
    idx = table_start_line - 1
    while idx >= 0 and checked < 2:
        candidate = lines_no_eol[idx].strip()
        idx -= 1
        if not candidate:
            continue
        checked += 1
        if _ATX_HEADER_RE.match(candidate) or _is_pipe_row(candidate):
            break
        if _TABLE_CAPTION_RE.match(candidate):
            return candidate.strip("*_ ").strip()
        bold_match = _BOLD_CAPTION_RE.match(candidate)
        if bold_match:
            return bold_match.group(1).strip()

    if nearest_heading:
        return nearest_heading
    return "Untitled"


def _scan_markdown_tables(
    text: str,
    page_map: Sequence[PageSpan],
) -> list[_ParsedPipeTable]:
    raw_lines = text.splitlines(keepends=True)
    if not raw_lines:
        return []

    lines_no_eol = [ln.rstrip("\r\n") for ln in raw_lines]
    line_starts: list[int] = []
    line_ends: list[int] = []
    cursor = 0
    for ln in raw_lines:
        line_starts.append(cursor)
        cursor += len(ln)
        line_ends.append(cursor)

    # Precompute active fence & section path per line
    in_fence_at: list[bool] = []
    section_path_at: list[str | None] = []
    nearest_heading_at: list[str | None] = []
    header_stack: list[tuple[int, str]] = []
    fence_char: str | None = None
    fence_len = 0

    for line in lines_no_eol:
        fence_char, fence_len, is_fence_line = _update_fence_state(line, fence_char, fence_len)
        in_fence_at.append(is_fence_line or fence_char is not None)
        if not in_fence_at[-1]:
            h_match = _ATX_HEADER_RE.match(line)
            if h_match:
                level = len(h_match.group(1))
                title = h_match.group(2).strip()
                while header_stack and header_stack[-1][0] >= level:
                    header_stack.pop()
                header_stack.append((level, title))
        section_path_at.append(
            " > ".join(item[1] for item in header_stack) if header_stack else None
        )
        nearest_heading_at.append(header_stack[-1][1] if header_stack else None)

    page_breaks = {span.end_char for span in page_map[:-1]}
    tables: list[_ParsedPipeTable] = []
    idx = 0
    total_lines = len(lines_no_eol)

    while idx + 2 < total_lines:
        if (
            not in_fence_at[idx]
            and not in_fence_at[idx + 1]
            and _is_pipe_row(lines_no_eol[idx])
            and _PIPE_SEPARATOR_RE.match(lines_no_eol[idx + 1])
        ):
            headers = _split_pipe_cells(lines_no_eol[idx])
            col_count = len(headers)
            row_idx = idx + 2
            rows: list[list[str]] = []
            raw_parts: list[str] = [lines_no_eol[idx], lines_no_eol[idx + 1]]

            while row_idx < total_lines:
                if (
                    not in_fence_at[row_idx]
                    and _is_pipe_row(lines_no_eol[row_idx])
                    and not _PIPE_SEPARATOR_RE.match(lines_no_eol[row_idx])
                ):
                    cells = _split_pipe_cells(lines_no_eol[row_idx])
                    if len(cells) == col_count:
                        rows.append(cells)
                        raw_parts.append(lines_no_eol[row_idx])
                        row_idx += 1
                        continue

                # Check for page-boundary split continuation onto next page
                lookahead = row_idx
                saw_blank = False
                while lookahead < total_lines and not lines_no_eol[lookahead].strip():
                    saw_blank = True
                    lookahead += 1

                if saw_blank and lookahead < total_lines and not in_fence_at[lookahead]:
                    prev_end_char = line_starts[row_idx - 1] + len(lines_no_eol[row_idx - 1])
                    gap_text = text[prev_end_char : line_starts[lookahead]]
                    crosses_page = (
                        not page_map
                        or any(prev_end_char <= pb <= line_starts[lookahead] for pb in page_breaks)
                        or "\n\n" in gap_text
                    )
                    if crosses_page and _is_pipe_row(lines_no_eol[lookahead]):
                        next_cells = _split_pipe_cells(lines_no_eol[lookahead])
                        if len(next_cells) == col_count:
                            # Case 1: duplicated header + separator on page N+1
                            if (
                                lookahead + 1 < total_lines
                                and not in_fence_at[lookahead + 1]
                                and _PIPE_SEPARATOR_RE.match(lines_no_eol[lookahead + 1])
                            ):
                                norm_prev = [h.strip().lower() for h in headers]
                                norm_next = [h.strip().lower() for h in next_cells]
                                if norm_prev == norm_next:
                                    raw_parts.append(lines_no_eol[lookahead])
                                    raw_parts.append(lines_no_eol[lookahead + 1])
                                    row_idx = lookahead + 2
                                    continue
                                break
                            # Case 2: headerless pipe continuation rows on page N+1
                            if not _PIPE_SEPARATOR_RE.match(lines_no_eol[lookahead]):
                                rows.append(next_cells)
                                raw_parts.append(lines_no_eol[lookahead])
                                row_idx = lookahead + 1
                                continue
                break

            if rows:
                end_line = row_idx - 1
                # Strip any trailing newline from end_char so paragraph spacing remains intact
                table_end_char = line_starts[end_line] + len(lines_no_eol[end_line])
                caption = _resolve_table_caption(
                    lines_no_eol,
                    idx,
                    nearest_heading=nearest_heading_at[idx],
                )
                tables.append(
                    _ParsedPipeTable(
                        start_line=idx,
                        end_line=end_line,
                        start_char=line_starts[idx],
                        end_char=table_end_char,
                        headers=headers,
                        rows=rows,
                        raw_markdown="\n".join(raw_parts),
                        section_path=section_path_at[idx],
                        nearest_heading=nearest_heading_at[idx],
                        caption=caption,
                    )
                )
                idx = row_idx
                continue
        idx += 1

    return tables


def _serialize_kv_table(table: _ParsedPipeTable) -> tuple[str, list[str]]:
    header_line = f"Table: {table.caption}"
    col_names = [h.strip() or f"Col{i + 1}" for i, h in enumerate(table.headers)]
    row_lines: list[str] = []
    for row in table.rows:
        pairs = [
            f"{col}: {val.strip()}" for col, val in zip(col_names, row, strict=True) if val.strip()
        ]
        if pairs:
            row_lines.append(f"- {' | '.join(pairs)}")
    return header_line, row_lines


def compress_markdown_tables(
    text: str,
    page_map: Sequence[PageSpan] = (),
) -> CompressedDocument:
    """Stitch page-split Markdown pipe tables and serialize rows into Key-Value blocks."""
    if not text:
        return CompressedDocument(text=text, page_map=list(page_map), table_segments=[])

    parsed_tables = _scan_markdown_tables(text, page_map)
    if not parsed_tables:
        return CompressedDocument(text=text, page_map=list(page_map), table_segments=[])

    out_parts: list[str] = []
    replacements: list[tuple[int, int, int]] = []
    segments: list[CompressedTableSegment] = []
    cursor = 0
    new_cursor = 0

    for table in parsed_tables:
        header_line, row_lines = _serialize_kv_table(table)
        if not row_lines:
            continue

        prefix = text[cursor : table.start_char]
        out_parts.append(prefix)
        new_cursor += len(prefix)

        kv_block = f"{header_line}\n" + "\n".join(row_lines)
        seg_start = new_cursor
        out_parts.append(kv_block)
        new_cursor += len(kv_block)

        replacements.append((table.start_char, table.end_char, len(kv_block)))
        segments.append(
            CompressedTableSegment(
                start_char=seg_start,
                end_char=new_cursor,
                caption=table.caption,
                header_line=header_line,
                row_lines=row_lines,
                raw_table_markdown=table.raw_markdown,
                section_path=table.section_path,
            )
        )
        cursor = table.end_char

    out_parts.append(text[cursor:])
    new_text = "".join(out_parts)
    new_page_map = remap_page_spans(page_map, replacements)
    return CompressedDocument(
        text=new_text,
        page_map=new_page_map,
        table_segments=segments,
    )


def split_kv_table_rows(
    header_line: str,
    row_lines: Sequence[str],
    *,
    max_tokens: int,
) -> list[str]:
    """Split Key-Value table rows strictly on row boundaries, repeating ``header_line``."""
    if not row_lines:
        return []

    budget = max(16, max_tokens)
    chunks: list[str] = []
    current_rows: list[str] = []

    for row in row_lines:
        candidate = f"{header_line}\n" + "\n".join([*current_rows, row])
        if current_rows and count_tokens(candidate) > budget:
            chunks.append(f"{header_line}\n" + "\n".join(current_rows))
            current_rows = [row]
        else:
            current_rows.append(row)

    if current_rows:
        chunks.append(f"{header_line}\n" + "\n".join(current_rows))
    return chunks


def _slice_local_page_map(
    page_map: Sequence[PageSpan],
    slice_start: int,
    slice_end: int,
) -> list[PageSpan]:
    local: list[PageSpan] = []
    for span in page_map:
        if span.end_char <= slice_start or span.start_char >= slice_end:
            continue
        local.append(
            PageSpan(
                page_number=span.page_number,
                start_char=max(0, span.start_char - slice_start),
                end_char=max(0, min(slice_end, span.end_char) - slice_start),
            )
        )
    return local


def _standard_table_token_cap(config: ChunkingConfig) -> int:
    if isinstance(config, RecursiveConfig):
        return config.chunk_size
    if isinstance(config, MarkdownConfig):
        return config.max_chunk_size
    if isinstance(config, SemanticConfig):
        return config.max_chunk_size if config.max_chunk_size is not None else 1024
    return config.parent_chunk_size


async def chunk_with_kv_tables(
    compressed: CompressedDocument,
    *,
    config: ChunkingConfig,
    chunker: Chunker,
) -> list[ChunkDraft]:
    """Chunk prose via ``chunker`` while splitting KV tables strictly on row boundaries."""
    if not compressed.table_segments:
        return await chunker.chunk(compressed.text, page_map=compressed.page_map)

    prose_slices: list[tuple[int, int]] = []
    cursor = 0
    for seg in compressed.table_segments:
        if seg.start_char > cursor:
            prose_slices.append((cursor, seg.start_char))
        cursor = seg.end_char
    if cursor < len(compressed.text):
        prose_slices.append((cursor, len(compressed.text)))

    # Order all document blocks (prose and tables) chronologically
    events: list[tuple[int, CompressedTableSegment | None, int]] = []
    for p_start, p_end in prose_slices:
        if compressed.text[p_start:p_end].strip():
            events.append((p_start, None, p_end))
    for seg in compressed.table_segments:
        events.append((seg.start_char, seg, seg.end_char))
    events.sort(key=lambda item: item[0])

    if isinstance(config, ParentChildConfig):
        parent_drafts: list[ChunkDraft] = []
        child_drafts: list[ChunkDraft] = []

        for ev_start, ev_seg, ev_end in events:
            if ev_seg is None:
                local_text = compressed.text[ev_start:ev_end]
                local_pages = _slice_local_page_map(compressed.page_map, ev_start, ev_end)
                sub_drafts = await chunker.chunk(local_text, page_map=local_pages)
                old_to_new_parent: dict[int, int] = {}
                for d in sub_drafts:
                    if d.chunk_level == "parent":
                        new_p_idx = len(parent_drafts)
                        old_to_new_parent[d.chunk_index] = new_p_idx
                        abs_start = ev_start + d.start_char
                        abs_end = ev_start + d.end_char
                        parent_drafts.append(
                            ChunkDraft(
                                chunk_index=new_p_idx,
                                content=d.content,
                                token_count=d.token_count,
                                chunk_level="parent",
                                parent_temp_index=None,
                                page_number=(
                                    resolve_page_number(abs_start, compressed.page_map)
                                    or d.page_number
                                ),
                                section_path=d.section_path,
                                start_char=abs_start,
                                end_char=abs_end,
                                metadata=dict(d.metadata),
                            )
                        )
                for d in sub_drafts:
                    if d.chunk_level != "parent":
                        mapped_parent = (
                            old_to_new_parent.get(d.parent_temp_index)
                            if d.parent_temp_index is not None
                            else None
                        )
                        abs_start = ev_start + d.start_char
                        abs_end = ev_start + d.end_char
                        child_drafts.append(
                            ChunkDraft(
                                chunk_index=len(child_drafts),
                                content=d.content,
                                token_count=d.token_count,
                                chunk_level=d.chunk_level,
                                parent_temp_index=mapped_parent,
                                page_number=(
                                    resolve_page_number(abs_start, compressed.page_map)
                                    or d.page_number
                                ),
                                section_path=d.section_path,
                                start_char=abs_start,
                                end_char=abs_end,
                                metadata=dict(d.metadata),
                            )
                        )
            else:
                table_meta = {
                    "raw_table_markdown": ev_seg.raw_table_markdown,
                    "table_caption": ev_seg.caption,
                }
                table_page = resolve_page_number(ev_seg.start_char, compressed.page_map)
                parent_blocks = split_kv_table_rows(
                    ev_seg.header_line,
                    ev_seg.row_lines,
                    max_tokens=config.parent_chunk_size,
                )
                for p_content in parent_blocks:
                    p_idx = len(parent_drafts)
                    parent_drafts.append(
                        ChunkDraft(
                            chunk_index=p_idx,
                            content=p_content,
                            token_count=count_tokens(p_content),
                            chunk_level="parent",
                            parent_temp_index=None,
                            page_number=table_page,
                            section_path=ev_seg.section_path,
                            start_char=ev_seg.start_char,
                            end_char=ev_seg.end_char,
                            metadata=dict(table_meta),
                        )
                    )
                    p_rows = p_content.splitlines()[1:]
                    child_blocks = split_kv_table_rows(
                        ev_seg.header_line,
                        p_rows,
                        max_tokens=config.child_chunk_size,
                    )
                    for c_content in child_blocks:
                        child_drafts.append(
                            ChunkDraft(
                                chunk_index=len(child_drafts),
                                content=c_content,
                                token_count=count_tokens(c_content),
                                chunk_level="child",
                                parent_temp_index=p_idx,
                                page_number=table_page,
                                section_path=ev_seg.section_path,
                                start_char=ev_seg.start_char,
                                end_char=ev_seg.end_char,
                                metadata=dict(table_meta),
                            )
                        )

        parent_count = len(parent_drafts)
        renumbered_children = [
            ChunkDraft(
                chunk_index=parent_count + idx,
                content=d.content,
                token_count=d.token_count,
                chunk_level=d.chunk_level,
                parent_temp_index=d.parent_temp_index,
                page_number=d.page_number,
                section_path=d.section_path,
                start_char=d.start_char,
                end_char=d.end_char,
                metadata=dict(d.metadata),
            )
            for idx, d in enumerate(child_drafts)
        ]
        return [*parent_drafts, *renumbered_children]

    standard_drafts: list[ChunkDraft] = []
    cap = _standard_table_token_cap(config)
    for ev_start, ev_seg, ev_end in events:
        if ev_seg is None:
            local_text = compressed.text[ev_start:ev_end]
            local_pages = _slice_local_page_map(compressed.page_map, ev_start, ev_end)
            sub_drafts = await chunker.chunk(local_text, page_map=local_pages)
            for d in sub_drafts:
                abs_start = ev_start + d.start_char
                abs_end = ev_start + d.end_char
                standard_drafts.append(
                    ChunkDraft(
                        chunk_index=len(standard_drafts),
                        content=d.content,
                        token_count=d.token_count,
                        chunk_level="standard",
                        page_number=(
                            resolve_page_number(abs_start, compressed.page_map) or d.page_number
                        ),
                        section_path=d.section_path,
                        start_char=abs_start,
                        end_char=abs_end,
                        metadata=dict(d.metadata),
                    )
                )
        else:
            table_meta = {
                "raw_table_markdown": ev_seg.raw_table_markdown,
                "table_caption": ev_seg.caption,
            }
            table_page = resolve_page_number(ev_seg.start_char, compressed.page_map)
            for t_content in split_kv_table_rows(
                ev_seg.header_line,
                ev_seg.row_lines,
                max_tokens=cap,
            ):
                standard_drafts.append(
                    ChunkDraft(
                        chunk_index=len(standard_drafts),
                        content=t_content,
                        token_count=count_tokens(t_content),
                        chunk_level="standard",
                        page_number=table_page,
                        section_path=ev_seg.section_path,
                        start_char=ev_seg.start_char,
                        end_char=ev_seg.end_char,
                        metadata=dict(table_meta),
                    )
                )
    return standard_drafts
