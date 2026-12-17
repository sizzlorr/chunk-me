"""Zero-LLM-cost structural document analyzer, heuristic fallback, and guardrail calibration."""

import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from chunk_me.schemas.chunking import (
    ChunkingConfig,
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
    TableFormat,
)
from chunk_me.schemas.profiler import ConfidenceTier, DocumentFeatures, ProfilerRecommendation
from chunk_me.services.chunkers.base import count_tokens
from chunk_me.services.table_compressor import count_dot_leader_stats

_ATX_HEADER_RE = re.compile(r"^(#{1,6})\s+\S")
_BOLD_SUBHEADING_RE = re.compile(r"^\s*\*\*[^*\n]{2,120}\*\*\s*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_TABLE_LINE_RE = re.compile(r"^\s*\|.+\|\s*$")
_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S")
_BLOCKQUOTE_RE = re.compile(r"^\s*>(?!>>)")

_DOT_LEADER_CHAR_RATIO_THRESHOLD = 0.05
_DOT_LEADER_LINE_COUNT_THRESHOLD = 15
_KV_TABLE_LINE_COUNT_THRESHOLD = 25
_KV_TABLE_RATIO_THRESHOLD = 0.05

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

_EXCERPT_LIMIT = 300


def _detect_format(filename: str, content_type: str) -> Literal["pdf", "markdown", "text"]:
    ext = Path(filename).suffix.lower()
    lowered_ct = content_type.lower()
    if ext == ".pdf" or "pdf" in lowered_ct:
        return "pdf"
    if ext == ".md" or "markdown" in lowered_ct:
        return "markdown"
    return "text"


def _clip_excerpt(slice_text: str) -> str:
    collapsed = " ".join(slice_text.split())
    if len(collapsed) <= _EXCERPT_LIMIT:
        return collapsed
    return collapsed[: _EXCERPT_LIMIT - 3].rstrip() + "..."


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


def _percentile_95(values: list[int]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(float(ordered[0]), 2)
    pos = 0.95 * (len(ordered) - 1)
    lo = math.floor(pos)
    hi = min(len(ordered) - 1, lo + 1)
    frac = pos - lo
    interpolated = ordered[lo] + (ordered[hi] - ordered[lo]) * frac
    return round(float(interpolated), 2)


def _extract_stratified_samples(
    raw_text: str,
    *,
    hotspot_text: str | None = None,
    hotspot_label: str = "code_hotspot",
) -> tuple[list[str], list[str]]:
    """Sample 5 document bands (~10/30/50/70/90%) plus optional densest code/table hotspot."""
    stripped = raw_text.strip()
    if not stripped:
        return [], []
    if len(stripped) <= _EXCERPT_LIMIT:
        return [_clip_excerpt(stripped)], ["full"]

    total_len = len(stripped)
    max_start = max(0, total_len - _EXCERPT_LIMIT)
    zone_fractions: tuple[tuple[str, float], ...] = (
        ("10%", 0.0),
        ("30%", 0.25),
        ("50%", 0.50),
        ("70%", 0.72),
        ("90%", 1.0),
    )

    excerpts: list[str] = []
    zones: list[str] = []
    for label, frac in zone_fractions:
        start = min(max_start, max(0, round(max_start * frac)))
        clipped = _clip_excerpt(stripped[start : start + _EXCERPT_LIMIT])
        if clipped and clipped not in excerpts:
            excerpts.append(clipped)
            zones.append(label)

    if hotspot_text:
        clipped_hotspot = _clip_excerpt(hotspot_text)
        if clipped_hotspot and clipped_hotspot not in excerpts:
            excerpts.append(clipped_hotspot)
            zones.append(hotspot_label)

    return excerpts, zones


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        clean = item.strip()
        if clean and clean not in seen:
            seen.add(clean)
            result.append(clean)
    return result


def _apply_m14_calibration(
    config: ChunkingConfig,
    alternative_config: ChunkingConfig | None,
    features: DocumentFeatures,
    reasoning: str,
    factors: list[str],
) -> tuple[ChunkingConfig, ChunkingConfig | None, str]:
    """Apply deterministic M14 flags, clamp unsupported header stripping, and update notes."""
    m14_updates: dict[str, object] = {}
    notes: list[str] = []
    existing_lower = reasoning.lower()

    if features.header_footer_blocks_stripped > 0:
        m14_updates["strip_headers_footers"] = True
        factors.append(
            f"Repeating headers/footers ({features.header_footer_blocks_stripped} blocks)"
        )
        if "strip_headers_footers" not in existing_lower and "running header" not in existing_lower:
            notes.append(
                f"Enabled strip_headers_footers ({features.header_footer_blocks_stripped} "
                "repeating margin blocks removed)."
            )
    elif config.strip_headers_footers or (
        alternative_config is not None and alternative_config.strip_headers_footers
    ):
        m14_updates["strip_headers_footers"] = False

    if (
        features.dot_leader_char_ratio >= _DOT_LEADER_CHAR_RATIO_THRESHOLD
        or features.dot_leader_line_count >= _DOT_LEADER_LINE_COUNT_THRESHOLD
    ):
        m14_updates["normalize_dot_leaders"] = True
        factors.append(f"Dot-leader table bloat ({features.dot_leader_line_count} lines)")
        if "dot" not in existing_lower:
            notes.append(
                f"Enabled normalize_dot_leaders ({features.dot_leader_line_count} "
                "dot-leader lines)."
            )

    if (
        features.table_line_count >= _KV_TABLE_LINE_COUNT_THRESHOLD
        or features.table_ratio >= _KV_TABLE_RATIO_THRESHOLD
    ):
        kv_format: TableFormat = "key_value"
        m14_updates["table_format"] = kv_format
        factors.append("Key-value table compression enabled")
        if "key-value" not in existing_lower and "table_format" not in existing_lower:
            notes.append("Enabled Key-Value table compression for dense Markdown/pipe tables.")

    if m14_updates:
        config = config.model_copy(update=m14_updates)
        if alternative_config is not None:
            alternative_config = alternative_config.model_copy(update=m14_updates)

    if notes:
        reasoning = f"{reasoning.rstrip()} {' '.join(notes)}"

    return config, alternative_config, reasoning


def calibrate_recommendation(
    recommendation: ProfilerRecommendation,
    features: DocumentFeatures,
) -> ProfilerRecommendation:
    """Apply size bounds, alternative config, risk warnings, and confidence ceilings."""
    config = recommendation.recommended_config
    warnings = list(recommendation.risk_warnings)
    factors = list(recommendation.calibration_factors)
    alternative_config: ChunkingConfig | None = recommendation.alternative_config

    has_code_or_tables = (
        features.code_block_count > 0 or features.code_ratio >= 0.08 or features.table_ratio >= 0.05
    )
    is_long_for_semantic = features.token_count >= 3000

    # 1. Parameter guardrail: keep LLM/heuristic strategy transparent, but cap uncapped Semantic.
    if isinstance(config, SemanticConfig) and (has_code_or_tables or is_long_for_semantic):
        desired_cap = (
            1024 if (features.max_code_block_tokens >= 300 or features.code_ratio >= 0.15) else 800
        )
        safe_cap = max(config.min_chunk_size, desired_cap)
        if config.max_chunk_size is None or config.max_chunk_size > 1024:
            was_uncapped = config.max_chunk_size is None
            config = config.model_copy(update={"max_chunk_size": safe_cap})
            if was_uncapped:
                warnings.append(
                    f"Capped Semantic max_chunk_size to {safe_cap} tokens to prevent oversized "
                    "multi-page code or table chunks from diluting embeddings."
                )
            else:
                warnings.append(
                    f"Tightened Semantic max_chunk_size to {safe_cap} tokens to bound chunk "
                    "variance across technical sections."
                )

    use_prefix = features.page_count >= 4 or features.header_count >= 3
    heavy_technical_doc = (
        features.has_mixed_code_and_prose
        or features.max_code_block_tokens >= 200
        or features.page_count >= 8
        or features.token_count >= 6000
    )

    if isinstance(config, SemanticConfig) and heavy_technical_doc:
        warnings.append(
            "Semantic Breakpoints runs a 2-pass sentence embedding pipeline; on large technical "
            "documents this increases indexing latency and free-tier Gemini quota usage "
            "(consider switching embedding provider to OpenRouter if HTTP 429 occurs)."
        )
        if alternative_config is None:
            alternative_config = ParentChildConfig(
                parent_chunk_size=1200,
                parent_overlap=120,
                child_chunk_size=256,
                child_overlap=32,
                contextual_prefix=use_prefix,
                embedding_provider=config.embedding_provider,
            )
    elif features.token_count >= 12000:
        warnings.append(
            f"Large document (~{features.token_count:,} tokens): consider OpenRouter embeddings "
            "if Gemini free-tier per-minute quota limits (HTTP 429) occur."
        )

    if (
        features.has_mixed_code_and_prose
        and isinstance(config, ParentChildConfig)
        and alternative_config is None
    ):
        alternative_config = RecursiveConfig(
            chunk_size=768,
            chunk_overlap=96,
            contextual_prefix=use_prefix,
            embedding_provider=config.embedding_provider,
        )

    if (
        features.late_code_ratio >= 0.15
        and features.code_ratio > 0.0
        and features.late_code_ratio > features.code_ratio * 1.4
    ):
        warnings.append(
            "Detected higher code listing density in later chapters/appendices; verify chunk "
            "size caps keep full listings retrievable."
        )

    # 2. Deterministic confidence calibration & factor attribution.
    calibrated_conf = min(0.88, max(0.45, float(recommendation.confidence)))
    complexity_hits = 0

    if recommendation.used_fallback:
        factors.append("Heuristic fallback (no LLM review)")
        calibrated_conf = min(calibrated_conf, 0.78)

    if features.has_mixed_code_and_prose:
        factors.append("Mixed code and prose layout")
        calibrated_conf = min(calibrated_conf, 0.78)
        complexity_hits += 1

    if features.page_count >= 8:
        factors.append(f"Multi-page document ({features.page_count} pages)")
        calibrated_conf = min(calibrated_conf, 0.78)
        complexity_hits += 1

    high_p95_variance = features.paragraph_token_p95 >= 250.0 or (
        features.avg_paragraph_tokens > 0.0
        and features.paragraph_token_p95 >= features.avg_paragraph_tokens * 3.0
        and features.paragraph_token_p95 >= 120.0
    )
    if high_p95_variance:
        factors.append(
            f"High paragraph size variance (p95={round(features.paragraph_token_p95)} tok)"
        )
        calibrated_conf = min(calibrated_conf, 0.76)
        complexity_hits += 1

    if (
        features.late_code_ratio >= 0.15
        and features.code_ratio > 0.0
        and features.late_code_ratio > features.code_ratio * 1.4
    ):
        factors.append("Late-section code concentration")
        calibrated_conf = min(calibrated_conf, 0.74)
        complexity_hits += 1

    if features.table_ratio >= 0.10:
        factors.append("Dense tabular content")
        calibrated_conf = min(calibrated_conf, 0.76)
        complexity_hits += 1

    if recommendation.used_fallback and complexity_hits >= 3:
        calibrated_conf = min(calibrated_conf, 0.62)

    if not factors:
        factors.append("Uniform low-variance document structure")

    # 3. Deterministic M14 PDF preprocessing & KV table opt-in recommendations.
    config, alternative_config, reasoning = _apply_m14_calibration(
        config,
        alternative_config,
        features,
        recommendation.reasoning,
        factors,
    )

    calibrated_conf = round(max(0.45, min(0.88, calibrated_conf)), 2)
    confidence_tier: ConfidenceTier = (
        "high" if calibrated_conf >= 0.80 else ("medium" if calibrated_conf >= 0.65 else "low")
    )

    return recommendation.model_copy(
        update={
            "recommended_config": config,
            "reasoning": reasoning,
            "confidence": calibrated_conf,
            "confidence_tier": confidence_tier,
            "calibration_factors": _dedupe_preserve_order(factors),
            "risk_warnings": _dedupe_preserve_order(warnings),
            "alternative_config": alternative_config,
        }
    )


class DocumentStructureAnalyzer:
    """Extracts structural signals from normalized document text without LLM calls."""

    def analyze(
        self,
        *,
        raw_text: str,
        filename: str,
        content_type: str,
        page_count: int = 1,
        header_footer_blocks_stripped: int = 0,
        header_footer_samples: Sequence[str] | None = None,
    ) -> DocumentFeatures:
        """Compute structural metrics, late-section skew, and 5-zone stratified excerpts."""
        char_count = len(raw_text)
        word_count = len(raw_text.split())
        token_count = count_tokens(raw_text)

        paragraphs = [p.strip() for p in re.split(r"\n{2,}", raw_text) if p.strip()]
        paragraph_count = len(paragraphs)
        paragraph_tokens = [count_tokens(p) for p in paragraphs]
        avg_paragraph_tokens = (
            round(sum(paragraph_tokens) / paragraph_count, 2) if paragraph_count > 0 else 0.0
        )
        paragraph_token_p95 = _percentile_95(paragraph_tokens)

        header_count = 0
        max_header_depth = 0
        code_block_count = 0
        code_char_count = 0
        max_code_block_tokens = 0
        table_line_count = 0
        table_char_count = 0
        list_item_count = 0
        bold_subheading_count = 0
        max_section_tokens = 0
        current_section_lines: list[str] = []

        lines = raw_text.splitlines()
        total_lines = len(lines)
        midpoint_line = total_lines // 2
        late_total_chars = 0
        late_code_chars = 0

        fence_char: str | None = None
        fence_len = 0
        fenced_block_lines: list[str] = []
        unfenced_run: list[tuple[int, str]] = []
        unfenced_has_flattened = False
        table_run: list[str] = []

        best_code_block = ""
        best_code_tokens = 0
        best_table_block = ""

        def _flush_table_run() -> None:
            nonlocal best_table_block
            if table_run:
                joined = "\n".join(table_run)
                if len(joined) > len(best_table_block):
                    best_table_block = joined
                table_run.clear()

        def _flush_unfenced_run() -> None:
            nonlocal code_block_count, code_char_count, late_code_chars
            nonlocal max_code_block_tokens, best_code_block, best_code_tokens
            nonlocal unfenced_has_flattened
            while unfenced_run and not unfenced_run[-1][1].strip():
                unfenced_run.pop()
            non_blank_count = sum(1 for _, text in unfenced_run if text.strip())
            if non_blank_count >= 2 or (unfenced_has_flattened and non_blank_count >= 1):
                code_block_count += 1
                block_text = "\n".join(text for _, text in unfenced_run)
                block_tokens = count_tokens(block_text)
                max_code_block_tokens = max(max_code_block_tokens, block_tokens)
                if block_tokens >= best_code_tokens:
                    best_code_tokens = block_tokens
                    best_code_block = block_text
                for run_idx, run_line in unfenced_run:
                    line_chars = len(run_line) + 1
                    code_char_count += line_chars
                    if run_idx >= midpoint_line:
                        late_code_chars += line_chars
            unfenced_run.clear()
            unfenced_has_flattened = False

        for line_idx, line in enumerate(lines):
            line_chars = len(line) + 1
            if line_idx >= midpoint_line:
                late_total_chars += line_chars

            fence_match = _FENCE_RE.match(line)
            if fence_match:
                _flush_unfenced_run()
                _flush_table_run()
                marker = fence_match.group(1)
                if fence_char is None:
                    fence_char = marker[0]
                    fence_len = len(marker)
                    code_block_count += 1
                    fenced_block_lines = []
                elif marker[0] == fence_char and len(marker) >= fence_len:
                    fence_char = None
                    fence_len = 0
                    if fenced_block_lines:
                        block_text = "\n".join(fenced_block_lines)
                        block_tokens = count_tokens(block_text)
                        max_code_block_tokens = max(max_code_block_tokens, block_tokens)
                        if block_tokens >= best_code_tokens:
                            best_code_tokens = block_tokens
                            best_code_block = block_text
                        fenced_block_lines = []
                code_char_count += line_chars
                if line_idx >= midpoint_line:
                    late_code_chars += line_chars
                if header_count > 0:
                    current_section_lines.append(line)
                continue

            if fence_char is not None:
                fenced_block_lines.append(line)
                code_char_count += line_chars
                if line_idx >= midpoint_line:
                    late_code_chars += line_chars
                if header_count > 0:
                    current_section_lines.append(line)
                continue

            if _is_flattened_code_block(line):
                _flush_table_run()
                unfenced_run.append((line_idx, line))
                unfenced_has_flattened = True
                if header_count > 0:
                    current_section_lines.append(line)
                continue

            if _is_unfenced_code_line(line):
                _flush_table_run()
                unfenced_run.append((line_idx, line))
                if header_count > 0:
                    current_section_lines.append(line)
                continue

            # Allow single blank lines inside a multi-line unfenced code block without breaking it,
            # as long as we already have at least one code line; flush on non-blank lines.
            if not line.strip() and unfenced_run:
                unfenced_run.append((line_idx, line))
                if header_count > 0:
                    current_section_lines.append(line)
                continue

            _flush_unfenced_run()

            header_match = _ATX_HEADER_RE.match(line)
            if header_match:
                _flush_table_run()
                if header_count > 0 and current_section_lines:
                    max_section_tokens = max(
                        max_section_tokens,
                        count_tokens("\n".join(current_section_lines)),
                    )
                current_section_lines = [line]
                header_count += 1
                max_header_depth = max(max_header_depth, len(header_match.group(1)))
                continue

            if header_count > 0:
                current_section_lines.append(line)

            if _TABLE_LINE_RE.match(line):
                table_line_count += 1
                table_char_count += line_chars
                table_run.append(line)
                continue

            _flush_table_run()

            if _LIST_ITEM_RE.match(line):
                list_item_count += 1
                continue

            if _BOLD_SUBHEADING_RE.match(line):
                bold_subheading_count += 1

        if fence_char is not None and fenced_block_lines:
            block_text = "\n".join(fenced_block_lines)
            block_tokens = count_tokens(block_text)
            max_code_block_tokens = max(max_code_block_tokens, block_tokens)
            if block_tokens >= best_code_tokens:
                best_code_tokens = block_tokens
                best_code_block = block_text

        _flush_unfenced_run()
        _flush_table_run()

        if header_count > 0 and current_section_lines:
            max_section_tokens = max(
                max_section_tokens,
                count_tokens("\n".join(current_section_lines)),
            )

        safe_chars = max(1, char_count)
        safe_tokens_k = max(0.1, token_count / 1000.0)
        header_density = round(header_count / safe_tokens_k, 2)
        code_ratio = round(min(1.0, code_char_count / safe_chars), 4)
        table_ratio = round(min(1.0, table_char_count / safe_chars), 4)
        late_code_ratio = round(min(1.0, late_code_chars / max(1, late_total_chars)), 4)
        has_mixed_code_and_prose = bool(
            code_block_count >= 1
            and (code_ratio >= 0.06 or max_code_block_tokens >= 120)
            and (char_count - code_char_count) >= 200
        )

        dot_leader_line_count, dot_leader_char_ratio = count_dot_leader_stats(raw_text)
        clean_samples = [str(s).strip() for s in (header_footer_samples or ()) if str(s).strip()][
            :6
        ]

        hotspot_text: str | None = best_code_block or best_table_block or None
        hotspot_label = "code_hotspot" if best_code_block else "table_hotspot"
        sample_excerpts, sample_zones = _extract_stratified_samples(
            raw_text,
            hotspot_text=hotspot_text,
            hotspot_label=hotspot_label,
        )

        return DocumentFeatures(
            char_count=char_count,
            word_count=word_count,
            token_count=token_count,
            page_count=max(1, page_count),
            paragraph_count=paragraph_count,
            avg_paragraph_tokens=avg_paragraph_tokens,
            header_count=header_count,
            header_density_per_1k_tokens=header_density,
            max_header_depth=max_header_depth,
            code_block_count=code_block_count,
            code_ratio=code_ratio,
            table_line_count=table_line_count,
            table_ratio=table_ratio,
            list_item_count=list_item_count,
            bold_subheading_count=bold_subheading_count,
            max_section_tokens=max_section_tokens,
            detected_format=_detect_format(filename, content_type),
            max_code_block_tokens=max_code_block_tokens,
            paragraph_token_p95=paragraph_token_p95,
            late_code_ratio=late_code_ratio,
            has_mixed_code_and_prose=has_mixed_code_and_prose,
            header_footer_blocks_stripped=max(0, header_footer_blocks_stripped),
            header_footer_samples=clean_samples,
            dot_leader_line_count=dot_leader_line_count,
            dot_leader_char_ratio=dot_leader_char_ratio,
            sample_zones=sample_zones,
            sample_excerpts=sample_excerpts,
        )

    def recommend_heuristic(self, features: DocumentFeatures) -> ProfilerRecommendation:
        """Deterministic fallback recommendation with calibration and safety guardrails."""
        has_dense_headers = (
            features.header_count >= 3 and features.header_density_per_1k_tokens >= 2.0
        )
        pdf_has_layout_skew = features.detected_format == "pdf" and (
            features.bold_subheading_count >= 3 or features.max_section_tokens > 800
        )
        use_prefix = features.page_count >= 4 or features.header_count >= 3
        is_large_technical_pdf = (
            features.detected_format == "pdf"
            and (features.page_count >= 8 or features.token_count >= 6000)
            and (
                features.has_mixed_code_and_prose
                or features.code_ratio >= 0.08
                or features.table_ratio >= 0.05
                or features.max_code_block_tokens >= 200
            )
        )

        if is_large_technical_pdf:
            return calibrate_recommendation(
                ProfilerRecommendation(
                    recommended_config=ParentChildConfig(
                        parent_chunk_size=1200,
                        parent_overlap=120,
                        child_chunk_size=256,
                        child_overlap=32,
                        contextual_prefix=use_prefix,
                    ),
                    reasoning=(
                        f"Heuristic fallback: multi-page {features.page_count}-page technical PDF "
                        f"with mixed code ({round(features.code_ratio * 100)}%) and prose/tables; "
                        "parent-child with contextual prefixes preserves multi-page listings "
                        "without Semantic 2-pass overhead."
                    ),
                    confidence=0.75,
                    used_fallback=True,
                ),
                features,
            )

        if has_dense_headers and not pdf_has_layout_skew:
            depth = max(1, min(3, features.max_header_depth or 3))
            headers = ["#", "##", "###"][:depth]
            return calibrate_recommendation(
                ProfilerRecommendation(
                    recommended_config=MarkdownConfig(
                        headers_to_split_on=headers,
                        max_chunk_size=800,
                        strip_headers=False,
                        contextual_prefix=use_prefix,
                    ),
                    reasoning=(
                        f"Heuristic fallback: detected {features.header_count} ATX headers "
                        f"({features.header_density_per_1k_tokens:.1f}/1k tokens) across "
                        f"{features.detected_format}; Markdown splitting preserves hierarchy."
                    ),
                    confidence=0.82,
                    used_fallback=True,
                ),
                features,
            )

        if features.detected_format == "pdf" and features.bold_subheading_count >= 3:
            return calibrate_recommendation(
                ProfilerRecommendation(
                    recommended_config=SemanticConfig(
                        breakpoint_threshold=0.75,
                        min_chunk_size=128,
                        contextual_prefix=use_prefix,
                    ),
                    reasoning=(
                        f"Heuristic fallback: PDF contains {features.bold_subheading_count} bold "
                        "sub-headings missed by layout-inferred ATX headers; semantic chunking "
                        "separates topic shifts cleanly."
                    ),
                    confidence=0.79,
                    used_fallback=True,
                ),
                features,
            )

        if (
            features.token_count >= 2500
            or features.page_count >= 4
            or features.avg_paragraph_tokens >= 140.0
        ):
            return calibrate_recommendation(
                ProfilerRecommendation(
                    recommended_config=ParentChildConfig(
                        parent_chunk_size=1200,
                        parent_overlap=96,
                        child_chunk_size=256,
                        child_overlap=32,
                        contextual_prefix=use_prefix,
                    ),
                    reasoning=(
                        f"Heuristic fallback: document spans {features.token_count} tokens "
                        f"across {features.page_count} page(s); parent-child retrieval pairs "
                        "focused child matching with full parent context."
                    ),
                    confidence=0.76,
                    used_fallback=True,
                ),
                features,
            )

        if pdf_has_layout_skew:
            return calibrate_recommendation(
                ProfilerRecommendation(
                    recommended_config=SemanticConfig(
                        breakpoint_threshold=0.75,
                        min_chunk_size=128,
                        contextual_prefix=use_prefix,
                    ),
                    reasoning=(
                        f"Heuristic fallback: PDF has coarse ATX sections up to "
                        f"{features.max_section_tokens} tokens; semantic chunking avoids merging "
                        "distinct topics into oversized chunks."
                    ),
                    confidence=0.76,
                    used_fallback=True,
                ),
                features,
            )

        return calibrate_recommendation(
            ProfilerRecommendation(
                recommended_config=RecursiveConfig(
                    chunk_size=512,
                    chunk_overlap=64,
                    contextual_prefix=use_prefix,
                ),
                reasoning=(
                    f"Heuristic fallback: balanced {features.token_count}-token document without "
                    "dense Markdown headers; recursive character splitting provides reliable "
                    "baseline recall."
                ),
                confidence=0.78,
                used_fallback=True,
            ),
            features,
        )
