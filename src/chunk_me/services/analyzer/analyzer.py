"""Zero-LLM-cost structural document analyzer and deterministic heuristic fallback."""

import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from chunk_me.schemas.chunking import (
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
)
from chunk_me.schemas.profiler import DocumentFeatures, ProfilerRecommendation
from chunk_me.services.analyzer.calibration import calibrate_recommendation
from chunk_me.services.analyzer.code_detection import (
    _ATX_HEADER_RE,
    _BOLD_SUBHEADING_RE,
    _FENCE_RE,
    _LIST_ITEM_RE,
    _TABLE_LINE_RE,
    _is_flattened_code_block,
    _is_unfenced_code_line,
)
from chunk_me.services.chunkers.base import count_tokens
from chunk_me.services.table_compressor import count_dot_leader_stats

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
