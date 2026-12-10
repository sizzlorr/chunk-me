"""Zero-LLM-cost structural document analyzer and heuristic fallback recommender."""

import re
from pathlib import Path
from typing import Literal

from chunk_me.schemas.chunking import (
    MarkdownConfig,
    ParentChildConfig,
    RecursiveConfig,
    SemanticConfig,
)
from chunk_me.schemas.profiler import DocumentFeatures, ProfilerRecommendation
from chunk_me.services.chunkers.base import count_tokens

_ATX_HEADER_RE = re.compile(r"^(#{1,6})\s+\S")
_BOLD_SUBHEADING_RE = re.compile(r"^\s*\*\*[^*\n]{2,120}\*\*\s*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_TABLE_LINE_RE = re.compile(r"^\s*\|.+\|\s*$")
_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S")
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


def _extract_sample_excerpts(raw_text: str) -> list[str]:
    stripped = raw_text.strip()
    if not stripped:
        return []
    if len(stripped) <= _EXCERPT_LIMIT:
        return [_clip_excerpt(stripped)]

    total_len = len(stripped)
    candidates = [
        stripped[:_EXCERPT_LIMIT],
        stripped[max(0, (total_len // 2) - (_EXCERPT_LIMIT // 2)) :][:_EXCERPT_LIMIT],
        stripped[max(0, total_len - _EXCERPT_LIMIT) :],
    ]
    excerpts: list[str] = []
    for cand in candidates:
        clipped = _clip_excerpt(cand)
        if clipped and clipped not in excerpts:
            excerpts.append(clipped)
    return excerpts


class DocumentStructureAnalyzer:
    """Extracts structural signals from normalized document text without LLM calls."""

    def analyze(
        self,
        *,
        raw_text: str,
        filename: str,
        content_type: str,
        page_count: int = 1,
    ) -> DocumentFeatures:
        """Compute structural metrics and compact representative excerpts."""
        char_count = len(raw_text)
        word_count = len(raw_text.split())
        token_count = count_tokens(raw_text)

        paragraphs = [p.strip() for p in re.split(r"\n{2,}", raw_text) if p.strip()]
        paragraph_count = len(paragraphs)
        avg_paragraph_tokens = (
            round(sum(count_tokens(p) for p in paragraphs) / paragraph_count, 2)
            if paragraph_count > 0
            else 0.0
        )

        header_count = 0
        max_header_depth = 0
        code_block_count = 0
        code_char_count = 0
        table_line_count = 0
        table_char_count = 0
        list_item_count = 0
        bold_subheading_count = 0
        max_section_tokens = 0
        current_section_lines: list[str] = []

        fence_char: str | None = None
        fence_len = 0

        for line in raw_text.splitlines():
            fence_match = _FENCE_RE.match(line)
            if fence_match:
                marker = fence_match.group(1)
                if fence_char is None:
                    fence_char = marker[0]
                    fence_len = len(marker)
                    code_block_count += 1
                elif marker[0] == fence_char and len(marker) >= fence_len:
                    fence_char = None
                    fence_len = 0
                code_char_count += len(line) + 1
                if header_count > 0:
                    current_section_lines.append(line)
                continue

            if fence_char is not None:
                code_char_count += len(line) + 1
                if header_count > 0:
                    current_section_lines.append(line)
                continue

            header_match = _ATX_HEADER_RE.match(line)
            if header_match:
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
                table_char_count += len(line) + 1
                continue

            if _LIST_ITEM_RE.match(line):
                list_item_count += 1
                continue

            if _BOLD_SUBHEADING_RE.match(line):
                bold_subheading_count += 1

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
            sample_excerpts=_extract_sample_excerpts(raw_text),
        )

    def recommend_heuristic(self, features: DocumentFeatures) -> ProfilerRecommendation:
        """Deterministic fallback recommendation when LLM generation is unavailable."""
        has_dense_headers = (
            features.header_count >= 3 and features.header_density_per_1k_tokens >= 2.0
        )
        pdf_has_layout_skew = features.detected_format == "pdf" and (
            features.bold_subheading_count >= 3 or features.max_section_tokens > 800
        )

        if has_dense_headers and not pdf_has_layout_skew:
            depth = max(1, min(3, features.max_header_depth or 3))
            headers = ["#", "##", "###"][:depth]
            return ProfilerRecommendation(
                recommended_config=MarkdownConfig(
                    headers_to_split_on=headers,
                    max_chunk_size=800,
                    strip_headers=False,
                ),
                reasoning=(
                    f"Heuristic fallback: detected {features.header_count} ATX headers "
                    f"({features.header_density_per_1k_tokens:.1f}/1k tokens) across "
                    f"{features.detected_format}; Markdown header splitting preserves hierarchy."
                ),
                confidence=0.78,
                used_fallback=True,
            )

        if features.detected_format == "pdf" and features.bold_subheading_count >= 3:
            return ProfilerRecommendation(
                recommended_config=SemanticConfig(
                    breakpoint_threshold=0.75,
                    min_chunk_size=128,
                ),
                reasoning=(
                    f"Heuristic fallback: PDF contains {features.bold_subheading_count} bold "
                    "sub-headings missed by layout-inferred ATX headers; semantic chunking "
                    "separates topic shifts cleanly."
                ),
                confidence=0.79,
                used_fallback=True,
            )

        if (
            features.token_count >= 2500
            or features.page_count >= 4
            or features.avg_paragraph_tokens >= 140.0
        ):
            return ProfilerRecommendation(
                recommended_config=ParentChildConfig(
                    parent_chunk_size=1200,
                    child_chunk_size=256,
                    child_overlap=32,
                ),
                reasoning=(
                    f"Heuristic fallback: document spans {features.token_count} tokens across "
                    f"{features.page_count} page(s); parent-child retrieval pairs focused child "
                    "matching with full parent context."
                ),
                confidence=0.74,
                used_fallback=True,
            )

        if pdf_has_layout_skew:
            return ProfilerRecommendation(
                recommended_config=SemanticConfig(
                    breakpoint_threshold=0.75,
                    min_chunk_size=128,
                ),
                reasoning=(
                    f"Heuristic fallback: PDF has coarse ATX sections up to "
                    f"{features.max_section_tokens} tokens; semantic chunking avoids merging "
                    "distinct topics into oversized chunks."
                ),
                confidence=0.76,
                used_fallback=True,
            )

        return ProfilerRecommendation(
            recommended_config=RecursiveConfig(
                chunk_size=512,
                chunk_overlap=64,
            ),
            reasoning=(
                f"Heuristic fallback: balanced {features.token_count}-token document without dense "
                "Markdown headers; recursive character splitting provides reliable baseline recall."
            ),
            confidence=0.72,
            used_fallback=True,
        )
