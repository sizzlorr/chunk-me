"""Zero-LLM-cost spatial PDF header/footer detection via sliding-window NumPy DBSCAN."""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

import numpy as np
import pymupdf
import pymupdf4llm
from numpy.typing import NDArray

from chunk_me.schemas.documents import PageSpan

MarginBand = Literal["top", "bottom"]

_DEFAULT_MARGIN_BAND_RATIO = 0.12
_MAX_MARGIN_TEXT_CHARS = 160
_MAX_MARGIN_HEIGHT_RATIO = 0.40
_MAX_SAMPLE_CHARS = 80
_MAX_SAMPLES = 6
_MAX_WINDOW_MARGIN_BLOCKS = 500

_NUMBERED_HEADING_RE = re.compile(r"^\d+(?:\.\d+)*\s+[A-Z]")
_DIGIT_RUN_RE = re.compile(r"\d+")
_MULTI_COLUMN_ROW_RE = re.compile(r"(?:\S\s{2,}\S|\t)")


@dataclass(frozen=True, slots=True)
class MarginBlock:
    """Single PDF text block located in a page's top or bottom margin band."""

    page_index: int
    x0: float
    y0: float
    x1: float
    y1: float
    page_width: float
    page_height: float
    text: str


@dataclass(frozen=True, slots=True)
class SpatialCleanupResult:
    """Cleaned Markdown output and diagnostics produced by spatial margin redaction."""

    cleaned_raw_text: str | None
    cleaned_page_map: list[PageSpan] | None
    header_footer_blocks_stripped: int
    header_footer_samples: list[str]


def normalize_margin_text(text: str) -> str:
    """Collapse whitespace and mask numeric runs so page numbers cluster identically."""
    collapsed = " ".join(text.split())
    return _DIGIT_RUN_RE.sub("#", collapsed)


def _is_guarded_heading_or_table(raw_text: str) -> bool:
    clean_text = " ".join(raw_text.split())
    if _NUMBERED_HEADING_RE.match(clean_text):
        return True
    if clean_text.count("|") >= 2:
        return True
    return bool(_MULTI_COLUMN_ROW_RE.search(raw_text) and _DIGIT_RUN_RE.search(clean_text))


def _is_margin_candidate_eligible(block: MarginBlock) -> MarginBand | None:
    if block.page_width <= 0.0 or block.page_height <= 0.0:
        return None
    clean_text = " ".join(block.text.split())
    if not clean_text or len(clean_text) > _MAX_MARGIN_TEXT_CHARS:
        return None
    height_ratio = (block.y1 - block.y0) / block.page_height
    if height_ratio <= 0.0 or height_ratio > _MAX_MARGIN_HEIGHT_RATIO:
        return None

    in_top = (block.y0 / block.page_height) <= _DEFAULT_MARGIN_BAND_RATIO
    in_bottom = (block.y1 / block.page_height) >= (1.0 - _DEFAULT_MARGIN_BAND_RATIO)
    if in_top and not in_bottom:
        return "top"
    if in_bottom and not in_top:
        return "bottom"
    if in_top and in_bottom:
        return (
            "top"
            if (block.y0 / block.page_height) <= (1.0 - block.y1 / block.page_height)
            else "bottom"
        )
    return None


def numpy_dbscan(
    points: NDArray[np.float64],
    *,
    eps: float = 0.045,
    min_samples: int = 4,
) -> list[int]:
    """Run deterministic pure-NumPy DBSCAN clustering returning label per point (-1 = noise)."""
    n_points = int(points.shape[0])
    if n_points == 0:
        return []
    if min_samples <= 1:
        return list(range(n_points))

    diffs = points[:, np.newaxis, :] - points[np.newaxis, :, :]
    dists = np.linalg.norm(diffs, axis=2)
    neighbors: list[list[int]] = [
        [int(idx) for idx in np.flatnonzero(dists[row] <= eps)] for row in range(n_points)
    ]

    labels = [-1] * n_points
    visited = [False] * n_points
    cluster_id = 0

    for idx in range(n_points):
        if visited[idx]:
            continue
        visited[idx] = True
        seed_neighbors = neighbors[idx]
        if len(seed_neighbors) < min_samples:
            continue

        labels[idx] = cluster_id
        queue = list(seed_neighbors)
        queued = set(queue)
        cursor = 0
        while cursor < len(queue):
            nbr = queue[cursor]
            cursor += 1
            if not visited[nbr]:
                visited[nbr] = True
                nbr_neighbors = neighbors[nbr]
                if len(nbr_neighbors) >= min_samples:
                    for cand in nbr_neighbors:
                        if cand not in queued:
                            queued.add(cand)
                            queue.append(cand)
            if labels[nbr] == -1:
                labels[nbr] = cluster_id
        cluster_id += 1

    return labels


def _iter_sliding_windows(page_count: int, window_size: int, stride: int) -> list[tuple[int, int]]:
    if page_count <= 0:
        return []
    if page_count <= window_size:
        return [(0, page_count)]
    windows: list[tuple[int, int]] = []
    start = 0
    while start < page_count:
        end = min(page_count, start + window_size)
        windows.append((start, end))
        if end >= page_count:
            break
        start += stride
    return windows


def detect_repeating_margin_blocks(
    blocks: Sequence[MarginBlock],
    *,
    page_count: int,
    window_size: int = 10,
    stride: int = 5,
    eps: float = 0.045,
    min_distinct_pages: int = 4,
) -> list[MarginBlock]:
    """Identify recurring header/footer blocks across sliding 10-page windows."""
    if page_count < min_distinct_pages or not blocks:
        return []

    band_blocks: dict[MarginBand, list[tuple[int, MarginBlock]]] = {"top": [], "bottom": []}
    for idx, block in enumerate(blocks):
        band = _is_margin_candidate_eligible(block)
        if band is not None:
            band_blocks[band].append((idx, block))

    matched_indices: set[int] = set()
    windows = _iter_sliding_windows(
        page_count, max(min_distinct_pages, window_size), max(1, stride)
    )

    bands: tuple[MarginBand, ...] = ("top", "bottom")
    for band in bands:
        candidates = band_blocks[band]
        if len(candidates) < min_distinct_pages:
            continue

        for w_start, w_end in windows:
            win_items = [
                (orig_idx, blk) for orig_idx, blk in candidates if w_start <= blk.page_index < w_end
            ]
            if (
                len({blk.page_index for _, blk in win_items}) < min_distinct_pages
                or len(win_items) > _MAX_WINDOW_MARGIN_BLOCKS
            ):
                continue

            coords = np.array(
                [
                    [
                        blk.x0 / blk.page_width,
                        blk.y0 / blk.page_height,
                        blk.y1 / blk.page_height,
                    ]
                    for _, blk in win_items
                ],
                dtype=np.float64,
            )
            labels = numpy_dbscan(coords, eps=eps, min_samples=min_distinct_pages)

            by_cluster: dict[int, list[tuple[int, MarginBlock]]] = {}
            for item, label in zip(win_items, labels, strict=True):
                if label >= 0:
                    by_cluster.setdefault(label, []).append(item)

            for cluster_items in by_cluster.values():
                if len({blk.page_index for _, blk in cluster_items}) < min_distinct_pages:
                    continue

                norm_pages: dict[str, set[int]] = {}
                for _, blk in cluster_items:
                    norm = normalize_margin_text(blk.text)
                    norm_pages.setdefault(norm, set()).add(blk.page_index)

                unguarded_min_pages = min(min_distinct_pages, 3)
                for orig_idx, blk in cluster_items:
                    norm = normalize_margin_text(blk.text)
                    required_pages = (
                        min_distinct_pages
                        if _is_guarded_heading_or_table(blk.text)
                        else unguarded_min_pages
                    )
                    if len(norm_pages.get(norm, set())) < required_pages:
                        continue
                    matched_indices.add(orig_idx)

    return [blocks[idx] for idx in sorted(matched_indices)]


def normalize_pdf_page_text(text: str) -> str:
    """Normalize extracted page Markdown identically to ``DocumentParser``."""
    return text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").strip()


def assemble_pdf_pages(raw_chunks: Sequence[dict[str, Any]]) -> tuple[str, list[PageSpan]]:
    """Join per-page ``pymupdf4llm`` chunks into Markdown text and ``PageSpan`` offsets."""
    parts: list[str] = []
    page_map: list[PageSpan] = []
    cursor = 0

    for idx, chunk in enumerate(raw_chunks, start=1):
        metadata = chunk.get("metadata")
        page_number = idx
        if isinstance(metadata, dict):
            raw_page_num = metadata.get("page_number")
            if isinstance(raw_page_num, int) and raw_page_num >= 1:
                page_number = raw_page_num

        raw_page_text = chunk.get("text")
        if not isinstance(raw_page_text, str):
            continue
        page_text = normalize_pdf_page_text(raw_page_text)
        if not page_text:
            continue

        if parts:
            cursor += 2  # "\n\n" separator
        start_char = cursor
        end_char = start_char + len(page_text)
        parts.append(page_text)
        page_map.append(
            PageSpan(
                page_number=page_number,
                start_char=start_char,
                end_char=end_char,
            )
        )
        cursor = end_char

    return "\n\n".join(parts), page_map


def _collect_sample_strings(blocks: Sequence[MarginBlock]) -> list[str]:
    samples: list[str] = []
    seen: set[str] = set()
    for block in blocks:
        clean = " ".join(block.text.split())
        if not clean:
            continue
        clipped = clean[:_MAX_SAMPLE_CHARS]
        norm = normalize_margin_text(clipped)
        if norm in seen:
            continue
        seen.add(norm)
        samples.append(clipped)
        if len(samples) >= _MAX_SAMPLES:
            break
    return samples


def extract_spatial_cleaned_pdf(
    pdf_bytes: bytes,
    *,
    page_count: int,
    markdown_extractor: Callable[[Any], list[dict[str, Any]]] | None = None,
) -> SpatialCleanupResult:
    """Detect and redact repeating PDF headers/footers in memory, returning cleaned Markdown."""
    if page_count < 4:
        return SpatialCleanupResult(
            cleaned_raw_text=None,
            cleaned_page_map=None,
            header_footer_blocks_stripped=0,
            header_footer_samples=[],
        )

    doc: Any = cast(Any, pymupdf).open(stream=pdf_bytes, filetype="pdf")
    try:
        margin_blocks: list[MarginBlock] = []
        for page_index in range(int(doc.page_count)):
            page = doc[page_index]
            rect = page.rect
            page_width = float(rect.width)
            page_height = float(rect.height)
            raw_blocks: list[tuple[Any, ...]] = page.get_text("blocks")
            for raw_block in raw_blocks:
                if len(raw_block) < 7:
                    continue
                block_type = int(raw_block[6])
                if block_type != 0:
                    continue
                text = str(raw_block[4] or "")
                if not text.strip():
                    continue
                margin_blocks.append(
                    MarginBlock(
                        page_index=page_index,
                        x0=float(raw_block[0]),
                        y0=float(raw_block[1]),
                        x1=float(raw_block[2]),
                        y1=float(raw_block[3]),
                        page_width=page_width,
                        page_height=page_height,
                        text=text,
                    )
                )

        matched = detect_repeating_margin_blocks(
            margin_blocks,
            page_count=int(doc.page_count),
        )
        if not matched:
            return SpatialCleanupResult(
                cleaned_raw_text=None,
                cleaned_page_map=None,
                header_footer_blocks_stripped=0,
                header_footer_samples=[],
            )

        by_page: dict[int, list[MarginBlock]] = {}
        for block in matched:
            by_page.setdefault(block.page_index, []).append(block)

        for page_index, page_blocks in by_page.items():
            page = doc[page_index]
            for block in page_blocks:
                redact_rect = cast(Any, pymupdf).Rect(block.x0, block.y0, block.x1, block.y1)
                page.add_redact_annot(redact_rect)
            page.apply_redactions(images=0, graphics=0)

        if markdown_extractor is not None:
            raw_chunks = markdown_extractor(doc)
        else:
            raw_chunks = pymupdf4llm.to_markdown(
                doc,
                page_chunks=True,
                write_images=False,
                embed_images=False,
                use_ocr=False,
                show_progress=False,
            )
        cleaned_text, cleaned_page_map = assemble_pdf_pages(raw_chunks)
        if not cleaned_text:
            return SpatialCleanupResult(
                cleaned_raw_text=None,
                cleaned_page_map=None,
                header_footer_blocks_stripped=0,
                header_footer_samples=[],
            )
        return SpatialCleanupResult(
            cleaned_raw_text=cleaned_text,
            cleaned_page_map=cleaned_page_map,
            header_footer_blocks_stripped=len(matched),
            header_footer_samples=_collect_sample_strings(matched),
        )
    finally:
        doc.close()
