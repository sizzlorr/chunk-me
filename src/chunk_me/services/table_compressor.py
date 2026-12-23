"""Pre-chunking dot-leader normalization, page-split table stitching, and KV serialization."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from chunk_me.core.logging import get_logger
from chunk_me.schemas.documents import PageSpan

_logger = get_logger(__name__)

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_ATX_HEADER_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_DOT_LEADER_RUN_RE = re.compile(r"(?:\.[ \t]*){4,}")
_DOT_LEADER_SPAN_RE = re.compile(r"[ \t]*(?:\.[ \t]*){4,}")
_PIPE_SEPARATOR_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")
_TABLE_CAPTION_RE = re.compile(
    r"^(?:Summary\s+)?Table\s+[A-Z0-9]+(?:[-.][A-Z0-9]+)*(?:[.:]\s*|\s+[-—]\s*|\s+)\S",
    re.IGNORECASE,
)
_BOLD_CAPTION_RE = re.compile(r"^\s*\*\*([^*\n]{2,140})\*\*\s*$")
_BR_TAG_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_MARK_TAG_RE = re.compile(r"</?mark>", re.IGNORECASE)
_SUP_FOOTNOTE_RE = re.compile(r"<sup>[^<]{1,6}</sup>", re.IGNORECASE)
_SUP_TAG_RE = re.compile(r"</?sup>", re.IGNORECASE)
_LEADING_DOT_RESIDUAL_RE = re.compile(r"^(?:\.(?:\s*\.){1,4}\s+|,\s+)(?=[-+$€£¥]?\d)")
_NUMERIC_CELL_RE = re.compile(r"^[-+($€£¥]?\s*\d[\d,]*(?:\.\d+)?%?\)?$")
_BARE_YEAR_RE = re.compile(r"^(?:19|20)\d{2}$")
_SYNTHETIC_COL_RE = re.compile(r"^Col\d+$")
_EXPLICIT_PERIOD_RE = re.compile(
    r"\b(?:FY\s*['\u2019]?\d{2,4}|Q[1-4](?:\s*['\u2019]?\d{2,4})?|H[12]\s*['\u2019]?\d{2,4}"
    r"|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec"
    r"|January|February|March|April|June|July|August|September|October|November|December)\b",
    re.IGNORECASE,
)
_PERIOD_TOKEN_RE = re.compile(
    r"\b(?:(?:19|20)\d{2}|FY\s*['\u2019]?\d{2,4}|Q[1-4](?:\s*['\u2019]?\d{2,4})?"
    r"|H[12]\s*['\u2019]?\d{2,4}"
    r"|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec"
    r"|January|February|March|April|June|July|August|September|October|November|December)\b",
    re.IGNORECASE,
)
_UNIT_LINE_RE = re.compile(r"^[\[(]\s*(?:numbers?\s+)?in\s+\w+[\])]$", re.IGNORECASE)
_GENERIC_SECTION_RE = re.compile(
    r"^(?:HOUSEHOLD DATA|ESTABLISHMENT DATA)$",
    re.IGNORECASE,
)

KV_SUBSECTION_PREFIX = "Sub-section: "

_COMPLETE_HEADER_WORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "of",
        "in",
        "no",
        "to",
        "by",
        "or",
        "on",
        "at",
        "for",
        "and",
        "the",
        "with",
        "from",
        "not",
        "all",
        "per",
        "sex",
        "age",
        "men",
        "women",
        "total",
        "people",
        "change",
        "percent",
        "index",
        "indexes",
        "average",
        "weekly",
        "hourly",
        "monthly",
        "annual",
        "seasonally",
        "adjusted",
        "unadjusted",
        "civilian",
        "labor",
        "force",
        "rate",
        "rates",
        "ratio",
        "employees",
        "workers",
        "hours",
        "earnings",
        "payrolls",
        "industry",
        "category",
        "status",
        "employment",
        "unemployment",
    }
)


def _clean_table_cell(raw: str, *, is_header: bool = False) -> str:
    """Normalize HTML layout tags, superscripts, whitespace, and dot-leader residuals."""
    cleaned = _BR_TAG_RE.sub(" ", raw)
    cleaned = _MARK_TAG_RE.sub("", cleaned)
    cleaned = _SUP_FOOTNOTE_RE.sub("", cleaned)
    cleaned = _SUP_TAG_RE.sub("", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if is_header:
        cleaned = re.sub(r"\*\*|__", "", cleaned)
        return re.sub(r"\s+", " ", cleaned).strip()
    return _LEADING_DOT_RESIDUAL_RE.sub("", cleaned).strip()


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


def _is_non_year_numeric(cell: str) -> bool:
    return bool(_NUMERIC_CELL_RE.match(cell)) and not bool(_BARE_YEAR_RE.match(cell))


def _has_period_token(text: str) -> bool:
    return bool(_PERIOD_TOKEN_RE.search(text))


def _is_plausible_year_span(years: Sequence[int]) -> bool:
    return bool(years) and (max(years) - min(years)) <= 20


@dataclass(frozen=True, slots=True)
class RejectedTableFallback:
    """Metadata for a pipe table rejected by KV validation and kept as raw Markdown."""

    caption: str
    reason: str
    start_char: int
    end_char: int


@dataclass(frozen=True, slots=True)
class CompressedDocument:
    """Document text and ``PageSpan`` map after Key-Value table compression."""

    text: str
    page_map: list[PageSpan]
    table_segments: list[CompressedTableSegment]
    rejected_tables: list[RejectedTableFallback] = field(default_factory=list)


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


def _replace_dot_leaders_in_pipe_row(line: str) -> str:
    """Collapse dot-leader runs inside pipe-table cells without adding extra columns."""
    leading_ws = line[: len(line) - len(line.lstrip(" \t"))]
    stripped = line.strip()
    has_leading_pipe = stripped.startswith("|")
    has_trailing_pipe = stripped.endswith("|") and not stripped.endswith("\\|")
    cells = _split_pipe_cells(stripped)
    cleaned_cells = [
        re.sub(r"[ \t]{2,}", " ", _DOT_LEADER_SPAN_RE.sub(" ", cell)).strip() for cell in cells
    ]
    inner = " | ".join(cleaned_cells)
    prefix = "| " if has_leading_pipe else ""
    suffix = " |" if has_trailing_pipe else ""
    return f"{leading_ws}{prefix}{inner}{suffix}"


def _replace_dot_leaders_in_line(line: str) -> str:
    if _is_pipe_row(line) and not _PIPE_SEPARATOR_RE.match(line):
        return _replace_dot_leaders_in_pipe_row(line)

    leading_ws = line[: len(line) - len(line.lstrip(" \t"))]
    stripped = line.lstrip(" \t")
    matches = list(_DOT_LEADER_SPAN_RE.finditer(stripped))
    if not matches:
        return line

    out: list[str] = []
    cursor = 0
    for match in matches:
        left_chunk = stripped[cursor : match.start()]
        right_tail = stripped[match.end() :]
        out.append(left_chunk)
        has_left = bool("".join(out).strip())
        has_right = bool(right_tail.strip())
        if has_left and has_right:
            out.append(" | ")
        cursor = match.end()
    out.append(
        stripped[cursor:].lstrip(" \t") if matches[-1].end() == cursor else stripped[cursor:]
    )
    collapsed = "".join(out)
    normalized = re.sub(r"(?:[ \t]*\|[ \t]*)+", " | ", collapsed).strip(" \t")
    return f"{leading_ws}{normalized}"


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
            new_lines.append(f"{replaced_body}{eol}")
            if len(replaced_body) != len(body):
                replacements.append((offset, offset + len(body), len(replaced_body)))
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
    first_bold_caption: str | None = None
    while idx >= 0 and checked < 4:
        raw_candidate = lines_no_eol[idx].strip()
        idx -= 1
        if not raw_candidate:
            continue
        checked += 1
        if _is_pipe_row(raw_candidate):
            break

        cleaned = _clean_table_cell(re.sub(r"^#{1,6}\s+", "", raw_candidate), is_header=True)
        cleaned = cleaned.strip("*_ ").strip()
        if not cleaned or _UNIT_LINE_RE.match(cleaned) or _GENERIC_SECTION_RE.match(cleaned):
            continue

        if _TABLE_CAPTION_RE.match(cleaned):
            return cleaned

        bold_match = _BOLD_CAPTION_RE.match(raw_candidate)
        if bold_match and first_bold_caption is None:
            bold_clean = _clean_table_cell(bold_match.group(1), is_header=True)
            if bold_clean and not _GENERIC_SECTION_RE.match(bold_clean):
                first_bold_caption = bold_clean

    if first_bold_caption:
        return first_bold_caption
    if nearest_heading:
        cleaned_heading = _clean_table_cell(nearest_heading, is_header=True)
        if cleaned_heading:
            return cleaned_heading
    return "Untitled"


def _compute_line_context(
    lines_no_eol: Sequence[str],
) -> tuple[list[bool], list[str | None], list[str | None]]:
    """Precompute per-line code-fence state, ATX section path, and nearest heading."""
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

    return in_fence_at, section_path_at, nearest_heading_at


def _try_stitch_continuation(
    lines_no_eol: Sequence[str],
    line_starts: Sequence[int],
    in_fence_at: Sequence[bool],
    page_breaks: set[int],
    *,
    row_idx: int,
    headers: Sequence[str],
    col_count: int,
) -> tuple[int, list[str], list[list[str]]] | None:
    """Stitch a page-split continuation table across a ``PageSpan`` boundary if matched."""
    total_lines = len(lines_no_eol)
    lookahead = row_idx
    saw_blank = False
    while lookahead < total_lines and not lines_no_eol[lookahead].strip():
        saw_blank = True
        lookahead += 1

    if not saw_blank or lookahead >= total_lines or in_fence_at[lookahead]:
        return None

    prev_end_char = line_starts[row_idx - 1] + len(lines_no_eol[row_idx - 1])
    crosses_page = bool(page_breaks) and any(
        prev_end_char <= pb <= line_starts[lookahead] for pb in page_breaks
    )
    if not crosses_page or not _is_pipe_row(lines_no_eol[lookahead]):
        return None

    next_cells = _split_pipe_cells(lines_no_eol[lookahead])
    if len(next_cells) != col_count:
        return None

    # Case 1: duplicated header + separator on page N+1
    if (
        lookahead + 1 < total_lines
        and not in_fence_at[lookahead + 1]
        and _PIPE_SEPARATOR_RE.match(lines_no_eol[lookahead + 1])
    ):
        norm_prev = [h.strip().lower() for h in headers]
        norm_next = [h.strip().lower() for h in next_cells]
        if norm_prev == norm_next:
            return lookahead + 2, [lines_no_eol[lookahead], lines_no_eol[lookahead + 1]], []
        return None

    # Case 2: headerless pipe continuation row on page N+1
    if not _PIPE_SEPARATOR_RE.match(lines_no_eol[lookahead]):
        return lookahead + 1, [lines_no_eol[lookahead]], [next_cells]

    return None


def _scan_markdown_tables(
    text: str,
    page_map: Sequence[PageSpan],
) -> list[_ParsedPipeTable]:
    raw_lines = text.splitlines(keepends=True)
    if not raw_lines:
        return []

    lines_no_eol = [ln.rstrip("\r\n") for ln in raw_lines]
    line_starts: list[int] = []
    cursor = 0
    for ln in raw_lines:
        line_starts.append(cursor)
        cursor += len(ln)

    in_fence_at, section_path_at, nearest_heading_at = _compute_line_context(lines_no_eol)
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

                stitched = _try_stitch_continuation(
                    lines_no_eol,
                    line_starts,
                    in_fence_at,
                    page_breaks,
                    row_idx=row_idx,
                    headers=headers,
                    col_count=col_count,
                )
                if stitched is None:
                    break
                next_idx, extra_raw, extra_rows = stitched
                raw_parts.extend(extra_raw)
                rows.extend(extra_rows)
                row_idx = next_idx

            if rows:
                end_line = row_idx - 1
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


def _join_header_fragments(fragments: Sequence[str]) -> str:
    """Reassemble super-header cells split mid-word across Markdown columns."""
    parts = [part for part in (_clean_table_cell(f, is_header=True) for f in fragments) if part]
    if not parts:
        return ""
    acc = parts[0]
    for frag in parts[1:]:
        prev_match = re.search(r"([A-Za-z]+)$", acc)
        next_match = re.match(r"^([A-Za-z]+)", frag)
        prev_word = prev_match.group(1) if prev_match else ""
        next_word = next_match.group(1) if next_match else ""
        should_glue = bool(
            frag[0].islower()
            and prev_word
            and (
                prev_word.lower() not in _COMPLETE_HEADER_WORDS
                or (len(next_word) <= 3 and next_word.lower() not in _COMPLETE_HEADER_WORDS)
            )
        )
        acc = f"{acc}{frag}" if should_glue else f"{acc} {frag}"
    return re.sub(r"\s+", " ", acc).strip()


def _is_subheader_row(raw_headers: Sequence[str], first_row: Sequence[str]) -> bool:
    """Detect whether ``first_row`` holds sub-column headers beneath a merged top header row."""
    if len(raw_headers) < 3 or len(first_row) != len(raw_headers):
        return False
    clean_super = [_clean_table_cell(h, is_header=True) for h in raw_headers]
    clean_sub = [_clean_table_cell(c, is_header=True) for c in first_row]

    super_has_merge_signal = any(cell == "" for cell in clean_super)

    non_empty_sub = [cell for cell in clean_sub if cell]
    min_required = max(2, (len(clean_sub) * 7 + 9) // 10)
    if len(non_empty_sub) < min_required:
        return False
    if any(_is_non_year_numeric(cell) for cell in non_empty_sub):
        return False

    sub_tail = [c.lower() for c in clean_sub[1:] if c]
    sub_has_repeats = len(sub_tail) >= 3 and len(set(sub_tail)) <= len(sub_tail) // 2

    year_cells = [int(c) for c in clean_sub[1:] if _BARE_YEAR_RE.match(c)]
    if year_cells:
        if _BARE_YEAR_RE.match(clean_sub[0]) and not sub_has_repeats:
            return False
        super_has_data_merge = any(cell == "" for cell in clean_super[1:])
        return sub_has_repeats or (super_has_data_merge and _is_plausible_year_span(year_cells))

    return super_has_merge_signal or sub_has_repeats


def _fallback_super_spans(super_cells: Sequence[str]) -> list[tuple[int, int]]:
    ncols = len(super_cells)
    non_empty_idx = [idx for idx in range(1, ncols) if super_cells[idx]]
    if not non_empty_idx:
        return [(1, ncols)]
    spans: list[tuple[int, int]] = []
    start = 1
    for pos, idx in enumerate(non_empty_idx):
        if pos == 0:
            continue
        if idx == non_empty_idx[pos - 1] + 1:
            continue
        spans.append((start, idx))
        start = idx
    # If all non-empty cells were adjacent (e.g. a single split phrase), keep one span.
    spans.append((start, ncols))
    return spans


def _flatten_two_row_headers(
    raw_headers: Sequence[str],
    first_row: Sequence[str],
) -> list[str]:
    """Flatten a merged two-row PDF pipe-table header into clean semantic column keys."""
    super_cells = [_clean_table_cell(h, is_header=True) for h in raw_headers]
    sub_cells = [_clean_table_cell(c, is_header=True) for c in first_row]
    ncols = len(super_cells)

    col0 = sub_cells[0] or super_cells[0] or "Category"
    anchor = sub_cells[1].lower()
    cycle_starts = (
        [idx for idx in range(1, ncols) if sub_cells[idx].lower() == anchor] if anchor else []
    )
    if len(cycle_starts) >= 2:
        spans: list[tuple[int, int]] = [
            (cycle_starts[i], cycle_starts[i + 1]) for i in range(len(cycle_starts) - 1)
        ]
        spans.append((cycle_starts[-1], ncols))
        last_start, last_end = spans[-1]
        last_idx = ncols - 1
        if (
            last_end - last_start >= 2
            and super_cells[last_idx]
            and sub_cells[last_idx].lower().startswith("from:")
        ):
            spans[-1] = (last_start, last_idx)
            spans.append((last_idx, ncols))
    else:
        spans = _fallback_super_spans(super_cells)

    flattened = [col0]
    for start, end in spans:
        group_label = _join_header_fragments(super_cells[start:end])
        for col_idx in range(start, end):
            sub_label = sub_cells[col_idx]
            if group_label and sub_label:
                if sub_label.lower().startswith("from:"):
                    flattened.append(f"{group_label} {sub_label}")
                else:
                    flattened.append(f"{group_label} ({sub_label})")
            else:
                flattened.append(group_label or sub_label or f"Col{col_idx + 1}")
    return flattened


def _is_subsection_header_row(raw_row: Sequence[str]) -> str | None:
    """Return a normalized sub-section title if ``raw_row`` is an intra-table group header."""
    if len(raw_row) < 2 or not raw_row[0].strip():
        return None
    if any(_clean_table_cell(cell, is_header=False) for cell in raw_row[1:]):
        return None

    raw_first = raw_row[0]
    label = _clean_table_cell(raw_first, is_header=True)
    if not label or _NUMERIC_CELL_RE.match(label):
        return None

    lowered = label.lower()
    if lowered.endswith((",", " and", " or", " of", " for")):
        return None
    if label.endswith("-") and not lowered.endswith("continued"):
        return None
    if any(len(tok) > 22 and tok.isalpha() and tok.islower() for tok in label.split()):
        return None

    has_bold = "**" in raw_first or "__" in raw_first
    is_continued = lowered.endswith("continued")
    is_all_caps = label == label.upper() and sum(ch.isalpha() for ch in label) >= 2
    if has_bold or is_continued or is_all_caps:
        return label
    return None


def _validate_kv_table(
    table: _ParsedPipeTable,
    col_names: Sequence[str],
    data_rows: Sequence[Sequence[str]],
    *,
    used_subheader: bool,
) -> str | None:
    """Validate flattened KV columns and rows; return a rejection reason or ``None``."""
    data_only_rows = [row for row in data_rows if _is_subsection_header_row(row) is None]
    numeric_cols = [
        idx
        for idx in range(1, len(col_names))
        if any(
            _NUMERIC_CELL_RE.match(_clean_table_cell(row[idx], is_header=False))
            for row in data_only_rows
        )
    ]
    if not numeric_cols:
        return None

    # Guard 1: reject synthetic ColN placeholders on populated numeric columns.
    if any(_SYNTHETIC_COL_RE.match(col_names[idx]) for idx in numeric_cols):
        return "synthetic_column_header"

    # Guard 2: reject duplicate keys across numeric columns.
    norm_keys = [col_names[idx].strip().lower() for idx in numeric_cols]
    if len(set(norm_keys)) < len(norm_keys):
        return "duplicate_numeric_column_keys"

    # Guard 3: reject unconsumed header/period rows leaking into the top data rows.
    for row_pos, row in enumerate(data_only_rows[:2]):
        has_later_numeric = any(
            _is_non_year_numeric(_clean_table_cell(later_row[col_idx], is_header=False))
            for later_row in data_only_rows[row_pos + 1 :]
            for col_idx in range(1, len(col_names))
        )
        if not has_later_numeric:
            continue
        tail = [_clean_table_cell(cell, is_header=True) for cell in row[1:]]
        non_empty_tail = [cell for cell in tail if cell]
        if len(non_empty_tail) < 2 or any(_is_non_year_numeric(cell) for cell in non_empty_tail):
            continue
        if sum(1 for cell in non_empty_tail if _EXPLICIT_PERIOD_RE.search(cell)) >= 2:
            return "unconsumed_period_row"
        if all(_BARE_YEAR_RE.match(cell) for cell in non_empty_tail):
            years = [int(cell) for cell in non_empty_tail]
            has_repeats = (
                len(non_empty_tail) >= 3
                and len({cell.lower() for cell in non_empty_tail}) <= len(non_empty_tail) // 2
            )
            super_has_data_merge = any(
                _clean_table_cell(h, is_header=True) == "" for h in table.headers[1:]
            )
            col0_empty = not _clean_table_cell(row[0], is_header=True)
            if _is_plausible_year_span(years) and (
                has_repeats or col0_empty or super_has_data_merge
            ):
                return "unconsumed_period_row"

    # Guard 4: conditional period preservation for columns whose raw header band had a period.
    raw_super = [_clean_table_cell(h, is_header=True) for h in table.headers]
    if used_subheader:
        effective_super = list(raw_super)
        last_non_empty = ""
        for idx in range(1, len(effective_super)):
            if effective_super[idx]:
                last_non_empty = effective_super[idx]
            elif last_non_empty:
                effective_super[idx] = last_non_empty
    else:
        effective_super = raw_super

    for idx in numeric_cols:
        raw_had_period = _has_period_token(effective_super[idx])
        if used_subheader and table.rows:
            raw_had_period = raw_had_period or _has_period_token(
                _clean_table_cell(table.rows[0][idx], is_header=True)
            )
        if raw_had_period and not _has_period_token(col_names[idx]):
            return "lost_period_in_column_key"

    return None


def _serialize_kv_table(table: _ParsedPipeTable) -> tuple[str, list[str], str | None]:
    header_line = f"Table: {table.caption}"
    used_subheader = bool(table.rows and _is_subheader_row(table.headers, table.rows[0]))
    if used_subheader:
        col_names = _flatten_two_row_headers(table.headers, table.rows[0])
        data_rows = table.rows[1:]
    else:
        col_names = [
            _clean_table_cell(h, is_header=True) or f"Col{i + 1}"
            for i, h in enumerate(table.headers)
        ]
        data_rows = table.rows

    rejection_reason = _validate_kv_table(
        table,
        col_names,
        data_rows,
        used_subheader=used_subheader,
    )
    if rejection_reason is not None:
        return header_line, [], rejection_reason

    row_lines: list[str] = []
    for row in data_rows:
        sub_label = _is_subsection_header_row(row)
        if sub_label is not None:
            row_lines.append(f"{KV_SUBSECTION_PREFIX}{sub_label}")
            continue
        pairs: list[str] = []
        for col, val in zip(col_names, row, strict=True):
            cleaned_val = _clean_table_cell(val, is_header=False)
            if cleaned_val:
                pairs.append(f"{col}: {cleaned_val}")
        if pairs:
            row_lines.append(f"- {' | '.join(pairs)}")
    return header_line, row_lines, None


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
    rejected_tables: list[RejectedTableFallback] = []
    cursor = 0
    new_cursor = 0

    for table in parsed_tables:
        header_line, row_lines, rejection_reason = _serialize_kv_table(table)
        if rejection_reason is not None:
            _logger.warning(
                "kv_table_rejected_fallback",
                caption=table.caption,
                reason=rejection_reason,
                column_count=len(table.headers),
            )
            rejected_tables.append(
                RejectedTableFallback(
                    caption=table.caption,
                    reason=rejection_reason,
                    start_char=table.start_char,
                    end_char=table.end_char,
                )
            )
            continue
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
        rejected_tables=rejected_tables,
    )
