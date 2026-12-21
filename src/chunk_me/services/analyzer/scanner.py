"""Stateful single-pass line scanner for structural document feature extraction."""

from dataclasses import dataclass, field

from chunk_me.services.analyzer.code_detection import (
    ATX_HEADER_RE,
    BOLD_SUBHEADING_RE,
    FENCE_RE,
    LIST_ITEM_RE,
    TABLE_LINE_RE,
    is_flattened_code_block,
    is_unfenced_code_line,
)
from chunk_me.services.chunkers.base import count_tokens


@dataclass
class ScanResult:
    """Aggregated line-scan counts and hotspot excerpts for a normalized document."""

    header_count: int = 0
    max_header_depth: int = 0
    code_block_count: int = 0
    code_char_count: int = 0
    max_code_block_tokens: int = 0
    table_line_count: int = 0
    table_char_count: int = 0
    list_item_count: int = 0
    bold_subheading_count: int = 0
    max_section_tokens: int = 0
    late_total_chars: int = 0
    late_code_chars: int = 0
    best_code_block: str = ""
    best_table_block: str = ""


@dataclass
class _ScanState:
    midpoint_line: int
    result: ScanResult = field(default_factory=ScanResult)
    current_section_lines: list[str] = field(default_factory=list)
    fence_char: str | None = None
    fence_len: int = 0
    fenced_block_lines: list[str] = field(default_factory=list)
    unfenced_run: list[tuple[int, str]] = field(default_factory=list)
    unfenced_has_flattened: bool = False
    table_run: list[str] = field(default_factory=list)
    best_code_tokens: int = 0

    def record_code_block(self, block_text: str) -> None:
        block_tokens = count_tokens(block_text)
        self.result.max_code_block_tokens = max(self.result.max_code_block_tokens, block_tokens)
        if block_tokens >= self.best_code_tokens:
            self.best_code_tokens = block_tokens
            self.result.best_code_block = block_text

    def flush_table_run(self) -> None:
        if self.table_run:
            joined = "\n".join(self.table_run)
            if len(joined) > len(self.result.best_table_block):
                self.result.best_table_block = joined
            self.table_run.clear()

    def flush_unfenced_run(self) -> None:
        while self.unfenced_run and not self.unfenced_run[-1][1].strip():
            self.unfenced_run.pop()
        non_blank_count = sum(1 for _, text in self.unfenced_run if text.strip())
        if non_blank_count >= 2 or (self.unfenced_has_flattened and non_blank_count >= 1):
            self.result.code_block_count += 1
            self.record_code_block("\n".join(text for _, text in self.unfenced_run))
            for run_idx, run_line in self.unfenced_run:
                line_chars = len(run_line) + 1
                self.result.code_char_count += line_chars
                if run_idx >= self.midpoint_line:
                    self.result.late_code_chars += line_chars
        self.unfenced_run.clear()
        self.unfenced_has_flattened = False

    def flush_section(self) -> None:
        if self.result.header_count > 0 and self.current_section_lines:
            self.result.max_section_tokens = max(
                self.result.max_section_tokens,
                count_tokens("\n".join(self.current_section_lines)),
            )


def scan_document_lines(raw_text: str) -> ScanResult:
    """Scan lines once to tally headers, code blocks, tables, lists, and late-section skew."""
    lines = raw_text.splitlines()
    state = _ScanState(midpoint_line=len(lines) // 2)
    res = state.result

    for line_idx, line in enumerate(lines):
        line_chars = len(line) + 1
        if line_idx >= state.midpoint_line:
            res.late_total_chars += line_chars

        fence_match = FENCE_RE.match(line)
        if fence_match:
            state.flush_unfenced_run()
            state.flush_table_run()
            marker = fence_match.group(1)
            if state.fence_char is None:
                state.fence_char = marker[0]
                state.fence_len = len(marker)
                res.code_block_count += 1
                state.fenced_block_lines = []
            elif marker[0] == state.fence_char and len(marker) >= state.fence_len:
                state.fence_char = None
                state.fence_len = 0
                if state.fenced_block_lines:
                    state.record_code_block("\n".join(state.fenced_block_lines))
                    state.fenced_block_lines = []
            res.code_char_count += line_chars
            if line_idx >= state.midpoint_line:
                res.late_code_chars += line_chars
            if res.header_count > 0:
                state.current_section_lines.append(line)
            continue

        if state.fence_char is not None:
            state.fenced_block_lines.append(line)
            res.code_char_count += line_chars
            if line_idx >= state.midpoint_line:
                res.late_code_chars += line_chars
            if res.header_count > 0:
                state.current_section_lines.append(line)
            continue

        if is_flattened_code_block(line):
            state.flush_table_run()
            state.unfenced_run.append((line_idx, line))
            state.unfenced_has_flattened = True
            if res.header_count > 0:
                state.current_section_lines.append(line)
            continue

        if is_unfenced_code_line(line):
            state.flush_table_run()
            state.unfenced_run.append((line_idx, line))
            if res.header_count > 0:
                state.current_section_lines.append(line)
            continue

        # Allow single blank lines inside a multi-line unfenced code block without breaking it,
        # as long as we already have at least one code line; flush on non-blank lines.
        if not line.strip() and state.unfenced_run:
            state.unfenced_run.append((line_idx, line))
            if res.header_count > 0:
                state.current_section_lines.append(line)
            continue

        state.flush_unfenced_run()

        header_match = ATX_HEADER_RE.match(line)
        if header_match:
            state.flush_table_run()
            state.flush_section()
            state.current_section_lines = [line]
            res.header_count += 1
            res.max_header_depth = max(res.max_header_depth, len(header_match.group(1)))
            continue

        if res.header_count > 0:
            state.current_section_lines.append(line)

        if TABLE_LINE_RE.match(line):
            res.table_line_count += 1
            res.table_char_count += line_chars
            state.table_run.append(line)
            continue

        state.flush_table_run()

        if LIST_ITEM_RE.match(line):
            res.list_item_count += 1
            continue

        if BOLD_SUBHEADING_RE.match(line):
            res.bold_subheading_count += 1

    if state.fence_char is not None and state.fenced_block_lines:
        state.record_code_block("\n".join(state.fenced_block_lines))

    state.flush_unfenced_run()
    state.flush_table_run()
    state.flush_section()
    return res
