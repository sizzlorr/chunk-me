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
from chunk_me.services.analyzer.scanner import scan_document_lines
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
        figure_count: int = 0,
        figure_samples: Sequence[str] | None = None,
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

        scan = scan_document_lines(raw_text)

        safe_chars = max(1, char_count)
        safe_tokens_k = max(0.1, token_count / 1000.0)
        header_density = round(scan.header_count / safe_tokens_k, 2)
        code_ratio = round(min(1.0, scan.code_char_count / safe_chars), 4)
        table_ratio = round(min(1.0, scan.table_char_count / safe_chars), 4)
        late_code_ratio = round(min(1.0, scan.late_code_chars / max(1, scan.late_total_chars)), 4)
        has_mixed_code_and_prose = bool(
            scan.code_block_count >= 1
            and (code_ratio >= 0.06 or scan.max_code_block_tokens >= 120)
            and (char_count - scan.code_char_count) >= 200
        )

        dot_leader_line_count, dot_leader_char_ratio = count_dot_leader_stats(raw_text)
        clean_samples = [str(s).strip() for s in (header_footer_samples or ()) if str(s).strip()][
            :6
        ]
        clean_figure_samples = [str(s).strip() for s in (figure_samples or ()) if str(s).strip()][
            :6
        ]

        hotspot_text: str | None = scan.best_code_block or scan.best_table_block or None
        hotspot_label = "code_hotspot" if scan.best_code_block else "table_hotspot"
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
            header_count=scan.header_count,
            header_density_per_1k_tokens=header_density,
            max_header_depth=scan.max_header_depth,
            code_block_count=scan.code_block_count,
            code_ratio=code_ratio,
            table_line_count=scan.table_line_count,
            table_ratio=table_ratio,
            list_item_count=scan.list_item_count,
            bold_subheading_count=scan.bold_subheading_count,
            max_section_tokens=scan.max_section_tokens,
            detected_format=_detect_format(filename, content_type),
            max_code_block_tokens=scan.max_code_block_tokens,
            paragraph_token_p95=paragraph_token_p95,
            late_code_ratio=late_code_ratio,
            has_mixed_code_and_prose=has_mixed_code_and_prose,
            header_footer_blocks_stripped=max(0, header_footer_blocks_stripped),
            header_footer_samples=clean_samples,
            dot_leader_line_count=dot_leader_line_count,
            dot_leader_char_ratio=dot_leader_char_ratio,
            figure_count=max(0, figure_count),
            figure_samples=clean_figure_samples,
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
