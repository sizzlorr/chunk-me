"""Unfenced, sequential-line-numbered, and `<br>`-flattened code detection heuristics."""

import re

_ATX_HEADER_RE = re.compile(r"^(#{1,6})\s+\S")
_BOLD_SUBHEADING_RE = re.compile(r"^\s*\*\*[^*\n]{2,120}\*\*\s*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_TABLE_LINE_RE = re.compile(r"^\s*\|.+\|\s*$")
_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S")
_BLOCKQUOTE_RE = re.compile(r"^\s*>(?!>>)")

_CODE_KEYWORD_RE = re.compile(
    r"^\s*(?:"
    r"(?:async\s+)?def\s+\w+\s*\(|"
    r"class\s+\w+\s*[:(]|"
    r"import\s+[\w.]+|"
    r"from\s+[\w.]+\s+import\s+|"
    r"@[a-zA-Z_][\w.]*(?:\(|$)|"
    r"#(?:include|define|pragma)\b|"
    r"(?:return|elif|raise|yield|await|global|nonlocal)\b|"
    r"(?:pass|break|continue)\s*$|"
    r"(?:try|else|finally)\s*:|"
    r"except\b[^:]*:|"
    r"(?:for|while|if|with|match|case)\s+.+:\s*$|"
    r"(?:const|let|var|function|public|private|static|struct|typedef|void|uint\d+_t|interface|package)\s+\w+|"
    r"type\s+\w+\s*=|"
    r"export\s+(?:default\s+)?(?:function|const|class|interface|type)\b|"
    r"fn\s+\w+\s*\(|"
    r"func\s+(?:\([^)]+\)\s*)?\w+\s*\("
    r")"
)
_PIO_INSTRUCTION_RE = re.compile(
    r"^\s*(?:pull|push|out|in_|set|jmp|wait|nop|wrap_target|wrap|mov|irq|side_set)\s*\("
)
_HEX_REG_OR_BITOP_RE = re.compile(
    r"\b0x[0-9a-fA-F]{2,}\b|(?:\b\w+\s*(?:<<|>>|\|=|&=)\s*\w+)|(?:\b\w+\s*=\s*[^=\s].*)"
)
_CODE_CALL_OR_SYNTAX_RE = re.compile(
    r"(?:^\s*[a-zA-Z_][\w.]*\([^)]*\)\s*(?:;|#.*)?$)|(?:[;{}]\s*$)"
)
_INDENTED_CODE_PUNCT_RE = re.compile(r"(?:[=(){}\[\];]|::|->|0x[0-9a-fA-F]+)")
_CODE_COMMENT_RE = re.compile(r"^\s*(?:_#.*_?|#\s+\S|#$|//.*|/\*.*|\*\s*/?)\s*$")
_TRAILING_COMMENT_RE = re.compile(r"\s+(?:_#.*_?|#.*|//.*)$")
_BR_SPLIT_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->")
_LEADING_LINE_NUM_RE = re.compile(r"^\s*\d{1,4}\s+(?=\S)")
_LEADING_BULLET_NUM_RE = re.compile(r"^\s*-\s+(?=\d{1,4}(?:\s|$))")
_INLINE_LINE_NUM_TOKEN_RE = re.compile(r"(?:(?<=^)|(?<=\s))(\d{1,4})(?=\s|$)")
_REPL_PROMPT_RE = re.compile(r"(?:^|\s)>>>(?=\s|$)")
_SHELL_CMD_START_RE = re.compile(
    r"^\s*\$\s+(?:sudo|git|pip\d*|python\d*|uv|npm|npx|yarn|pnpm|docker|kubectl|curl|wget|"
    r"cd|ls|mkdir|rm|cp|mv|cat|echo|export|chmod|chown|cmake|make|apt(?:-get)?|brew|ssh|"
    r"scp|rshell|minicom|ampy|picotool|mpremote|cargo|go|rustc|gcc|g\+\+|clang)\b"
)
_MULTI_SHELL_PROMPT_RE = re.compile(r"(?:^|\s)\$\s+[a-z][a-z0-9._-]*\b")
_STRONG_STMT_RE = re.compile(
    r"(?:^|\s)(?:(?:async\s+)?def\s+\w+\s*\(|class\s+\w+\s*[:(]|"
    r"from\s+[\w.]+\s+import\s+|import\s+[\w.]+|function\s+\w+\s*\(|"
    r"(?:const|let|var)\s+\w+\s*=|#include\s*[<\"])"
)
_CALL_ASSIGN_RE = re.compile(r"\b[a-zA-Z_]\w*\s*=\s*[a-zA-Z_][\w.]*\([^)]*\)")


def _strip_single_backtick_line(line: str) -> str:
    """Unwrap a full-line single-backtick inline code span if present."""
    stripped = line.strip()
    if (
        stripped.startswith("`")
        and stripped.endswith("`")
        and stripped.count("`") == 2
        and len(stripped) > 2
    ):
        return stripped[1:-1]
    return line


def _is_unfenced_code_line(
    line: str,
    *,
    allow_comments: bool = False,
    strip_line_num: bool = True,
) -> bool:
    """Detect non-Markdown-prose code lines emitted without fences (e.g., from PDFs)."""
    candidate = _strip_single_backtick_line(line)
    stripped = candidate.strip()
    if not stripped:
        return False
    if (
        _TABLE_LINE_RE.match(candidate)
        or _LIST_ITEM_RE.match(candidate)
        or _BLOCKQUOTE_RE.match(candidate)
        or _BOLD_SUBHEADING_RE.match(candidate)
    ):
        return False
    if allow_comments and _CODE_COMMENT_RE.match(candidate):
        return True
    if _ATX_HEADER_RE.match(candidate):
        return False

    normalized = _LEADING_LINE_NUM_RE.sub("", candidate) if strip_line_num else candidate

    if (
        _CODE_KEYWORD_RE.match(normalized)
        or _PIO_INSTRUCTION_RE.match(normalized)
        or _SHELL_CMD_START_RE.match(normalized)
    ):
        return True

    code_part = _TRAILING_COMMENT_RE.sub("", normalized).rstrip()
    if not code_part:
        code_part = normalized
    code_part_stripped = code_part.strip()
    word_count = len(code_part_stripped.split())

    if _CODE_CALL_OR_SYNTAX_RE.match(code_part) and word_count <= 10:
        return True

    if (
        _HEX_REG_OR_BITOP_RE.search(code_part)
        and word_count <= 12
        and not code_part_stripped.endswith(".")
    ):
        return True

    return bool(
        (candidate.startswith("    ") or candidate.startswith("\t"))
        and _INDENTED_CODE_PUNCT_RE.search(candidate)
    )


def _extract_sequential_numbered_segments(line: str) -> list[str] | None:
    """Extract code segments from a flattened PDF line with sequential line numbers."""
    cleaned = _LEADING_BULLET_NUM_RE.sub("", line)
    tokens = [
        (match.start(), match.end(), int(match.group(1)))
        for match in _INLINE_LINE_NUM_TOKEN_RE.finditer(cleaned)
    ]
    if len(tokens) < 2:
        return None

    best_chains: dict[int, list[tuple[int, int, int]]] = {}
    longest: list[tuple[int, int, int]] = []
    for token in tokens:
        val = token[2]
        prev_chain = best_chains.get(val - 1)
        candidate_chain = [*prev_chain, token] if prev_chain is not None else [token]
        if len(candidate_chain) > len(best_chains.get(val, [])):
            best_chains[val] = candidate_chain
        if len(candidate_chain) > len(longest):
            longest = candidate_chain

    if not (len(longest) >= 3 or (len(longest) == 2 and longest[0][0] == 0)):
        return None

    segments: list[str] = []
    for idx, (_, end_pos, _) in enumerate(longest):
        next_start = longest[idx + 1][0] if idx + 1 < len(longest) else len(cleaned)
        seg = cleaned[end_pos:next_start].strip()
        if seg:
            segments.append(seg)

    if not segments:
        return None

    if len(segments) == 1:
        if len(longest) >= 3 and _is_unfenced_code_line(
            segments[0], allow_comments=False, strip_line_num=False
        ):
            return segments
        return None

    code_like = sum(
        1
        for seg in segments
        if _is_unfenced_code_line(seg, allow_comments=True, strip_line_num=False)
    )
    if code_like >= 2 and (code_like / len(segments)) >= 0.45:
        return segments
    return None


def _is_br_flattened_code_line(line: str) -> bool:
    """Detect `<br>`-delimited PDF picture-text code or REPL blocks."""
    if not _BR_SPLIT_RE.search(line) or _TABLE_LINE_RE.match(line):
        return False
    cleaned = _HTML_COMMENT_RE.sub("", line)
    raw_pieces = [piece.strip() for piece in _BR_SPLIT_RE.split(cleaned) if piece.strip()]
    if len(raw_pieces) < 2:
        return False

    segments: list[str] = []
    has_repl_code = False
    bare_repl_count = 0
    for piece in raw_pieces:
        seg = _LEADING_LINE_NUM_RE.sub("", piece).strip()
        if not seg or seg.isdigit():
            continue
        if seg == ">>>":
            bare_repl_count += 1
            continue
        if seg.startswith(">>> "):
            repl_body = seg[4:].strip()
            if repl_body:
                if _is_unfenced_code_line(repl_body, allow_comments=False, strip_line_num=False):
                    has_repl_code = True
                segments.append(repl_body)
            continue
        segments.append(seg)

    if not segments:
        return False

    code_like = sum(
        1
        for seg in segments
        if _is_unfenced_code_line(seg, allow_comments=True, strip_line_num=False)
    )
    if has_repl_code and (code_like >= 1 or bare_repl_count >= 1):
        return True
    return len(segments) >= 2 and code_like >= 2 and (code_like / len(segments)) >= 0.45


def _is_flattened_code_block(line: str) -> bool:
    """Detect single-line flattened code listings, REPL sessions, or shell commands."""
    if not line.strip():
        return False
    if (
        _ATX_HEADER_RE.match(line)
        or _TABLE_LINE_RE.match(line)
        or _BLOCKQUOTE_RE.match(line)
        or _BOLD_SUBHEADING_RE.match(line)
    ):
        return False

    if _is_br_flattened_code_line(line):
        return True
    if _extract_sequential_numbered_segments(line) is not None:
        return True
    if _LIST_ITEM_RE.match(line):
        return False

    if len(_REPL_PROMPT_RE.findall(line)) >= 2:
        return True
    stripped = line.lstrip()
    if stripped.startswith(">>> ") and _is_unfenced_code_line(
        stripped[4:], allow_comments=False, strip_line_num=False
    ):
        return True

    if _SHELL_CMD_START_RE.match(line) or len(_MULTI_SHELL_PROMPT_RE.findall(line)) >= 2:
        return True

    if len(_STRONG_STMT_RE.findall(line)) >= 2:
        return True
    if len(_CALL_ASSIGN_RE.findall(line)) >= 2:
        return True
    return bool(
        line.count(";") >= 2 and ("{" in line or "}" in line) and "(" in line and ")" in line
    )
