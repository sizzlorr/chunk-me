"""Offline PyMuPDF raster and vector diagram extractor with thumbnail compression."""

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Literal, cast

import pymupdf

from chunk_me.core.logging import get_logger
from chunk_me.schemas.documents import FigureDraft

_logger = get_logger(__name__)

_CAPTION_RE = re.compile(
    r"^\s*(?:figure|fig\.|diagram|chart|schematic)(?:\s+\d+[a-z]?)?\s*[:.\-\u2013\u2014]?\s+[A-Za-z0-9\"'(].*",
    re.IGNORECASE,
)
_CAPTION_STOP_RE = re.compile(
    r"^\s*(?:figure|fig\.|diagram|chart|schematic|table|chapter|appendix)\b",
    re.IGNORECASE,
)
_MIN_SIDE_PTS = 120.0
_FULL_PAGE_RATIO = 0.90
_TABLE_OVERLAP_RATIO = 0.50
_MERGE_IOU_THRESHOLD = 0.40
_MERGE_CONTAINMENT_THRESHOLD = 0.80
_CAPTION_MAX_DISTANCE_PTS = 72.0
_SIDE_CAPTION_MAX_DISTANCE_PTS = 72.0
_SIDE_CAPTION_VERTICAL_TOLERANCE_PTS = 16.0
_CAPTION_MAX_LINES = 8
_CAPTION_MAX_CHARS = 240
_MAX_REPEAT_PAGES = 2
_BASE_DPI = 144.0
_JPEG_QUALITIES = (78, 62, 48)


@dataclass(slots=True)
class _RectCandidate:
    page_number: int
    x0: float
    y0: float
    x1: float
    y1: float
    source_type: Literal["raster", "vector"]
    xref: int | None = None

    @property
    def width(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(0.0, self.y1 - self.y0)

    @property
    def area(self) -> float:
        return self.width * self.height


@dataclass(slots=True)
class _EncodedCandidate:
    page_number: int
    x0: float
    y0: float
    source_type: Literal["raster", "vector"]
    area: float
    nearby_caption: str | None
    image_sha256: str
    image_bytes: bytes
    width: int
    height: int


def _rect_intersection_area(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    ix0 = max(a[0], b[0])
    iy0 = max(a[1], b[1])
    ix1 = min(a[2], b[2])
    iy1 = min(a[3], b[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    return (ix1 - ix0) * (iy1 - iy0)


def _should_merge(a: _RectCandidate, b: _RectCandidate) -> bool:
    inter = _rect_intersection_area((a.x0, a.y0, a.x1, a.y1), (b.x0, b.y0, b.x1, b.y1))
    if inter <= 0.0:
        return False
    min_area = min(a.area, b.area)
    if min_area > 0.0 and (inter / min_area) >= _MERGE_CONTAINMENT_THRESHOLD:
        return True
    union = a.area + b.area - inter
    return union > 0.0 and (inter / union) >= _MERGE_IOU_THRESHOLD


def _merge_candidates(candidates: list[_RectCandidate]) -> list[_RectCandidate]:
    merged = list(candidates)
    changed = True
    while changed:
        changed = False
        next_list: list[_RectCandidate] = []
        used = [False] * len(merged)
        for i, current in enumerate(merged):
            if used[i]:
                continue
            acc = _RectCandidate(
                page_number=current.page_number,
                x0=current.x0,
                y0=current.y0,
                x1=current.x1,
                y1=current.y1,
                source_type=current.source_type,
                xref=current.xref,
            )
            used[i] = True
            for j in range(i + 1, len(merged)):
                if used[j]:
                    continue
                other = merged[j]
                if _should_merge(acc, other):
                    acc.x0 = min(acc.x0, other.x0)
                    acc.y0 = min(acc.y0, other.y0)
                    acc.x1 = max(acc.x1, other.x1)
                    acc.y1 = max(acc.y1, other.y1)
                    if other.source_type == "vector":
                        acc.source_type = "vector"
                    used[j] = True
                    changed = True
            next_list.append(acc)
        merged = next_list
    return merged


def _overlaps_table(
    cand: _RectCandidate,
    table_rects: list[tuple[float, float, float, float]],
) -> bool:
    if cand.area <= 0.0:
        return False
    rect = (cand.x0, cand.y0, cand.x1, cand.y1)
    for t_rect in table_rects:
        inter = _rect_intersection_area(rect, t_rect)
        if inter / cand.area >= _TABLE_OVERLAP_RATIO:
            return True
    return False


def _join_caption_parts(parts: list[str]) -> str:
    """Join wrapped caption lines, preserving intra-word hyphens like ``Pico-`` + ``series``."""
    acc = ""
    for raw in parts:
        piece = raw.strip()
        if not piece:
            continue
        if not acc:
            acc = piece
        elif len(acc) >= 2 and acc[-1] == "-" and acc[-2].isalnum():
            acc = f"{acc}{piece}"
        else:
            acc = f"{acc} {piece}"
    return acc


def _matches_caption_column(
    block: tuple[float, float, float, float, str],
    seed: tuple[float, float, float, float, str],
    *,
    placement: Literal["below", "above", "left", "right"],
    cand: _RectCandidate,
) -> bool:
    """Return True if ``block`` lies in the same margin or horizontal column as ``seed``."""
    bx0, _by0, bx1, by1, _text = block
    sx0 = seed[0]
    sx1 = seed[2]
    if placement == "left":
        return bx1 <= cand.x0 + 8.0 and (abs(bx0 - sx0) <= 12.0 or abs(bx1 - sx1) <= 12.0)
    if placement == "right":
        return bx0 >= cand.x1 - 8.0 and (abs(bx0 - sx0) <= 12.0 or abs(bx1 - sx1) <= 12.0)
    horiz_overlap = min(cand.x1, bx1) - max(cand.x0, bx0)
    in_x_band = abs(bx0 - sx0) <= 24.0 or (bx0 >= cand.x0 - 24.0 and bx1 <= cand.x1 + 24.0)
    if horiz_overlap < -48.0 or not in_x_band:
        return False
    if placement == "below":
        return block[1] >= cand.y1 - 8.0
    return by1 <= cand.y0 + 8.0


def _stitch_caption_lines(
    seed: tuple[float, float, float, float, str],
    text_blocks: list[tuple[float, float, float, float, str]],
    *,
    placement: Literal["below", "above", "left", "right"],
    cand: _RectCandidate,
) -> str:
    """Stitch vertically consecutive wrapped caption lines following ``seed``."""
    sx0, sy0, sx1, sy1, stext = seed
    seed_clean = " ".join(stext.split())
    parts = [seed_clean]
    seed_lines = max(1, sum(1 for ln in stext.splitlines() if ln.strip()))
    line_h = max(6.0, (sy1 - sy0) / seed_lines)
    max_gap = max(10.0, line_h * 1.4)
    max_height_diff = max(4.0, line_h * 0.6)
    cur_y1 = sy1

    column_blocks = sorted(
        (
            b
            for b in text_blocks
            if b[1] >= sy0 and _matches_caption_column(b, seed, placement=placement, cand=cand)
        ),
        key=lambda b: (b[1], b[0]),
    )
    for bx0, by0, bx1, by1, text in column_blocks:
        if bx0 == sx0 and by0 == sy0 and bx1 == sx1 and by1 == sy1:
            continue
        if by0 < cur_y1 - 2.0:
            continue
        if by0 - cur_y1 > max_gap:
            break
        block_lines = max(1, sum(1 for ln in text.splitlines() if ln.strip()))
        block_line_h = (by1 - by0) / block_lines
        if abs(block_line_h - line_h) > max_height_diff:
            break
        clean = " ".join(text.split())
        if not clean or _CAPTION_STOP_RE.match(clean):
            break
        parts.append(clean)
        cur_y1 = max(cur_y1, by1)
        if len(parts) >= _CAPTION_MAX_LINES:
            break

    return _join_caption_parts(parts)[:_CAPTION_MAX_CHARS]


def _find_nearby_caption(
    cand: _RectCandidate,
    text_blocks: list[tuple[float, float, float, float, str]],
) -> str | None:
    CaptionPlacement = Literal["below", "above", "left", "right"]
    CaptionHit = tuple[float, CaptionPlacement, tuple[float, float, float, float, str]]

    below: list[CaptionHit] = []
    side: list[CaptionHit] = []
    above: list[CaptionHit] = []

    for block in text_blocks:
        bx0, by0, bx1, by1, text = block
        clean = " ".join(text.split())
        if not clean or not _CAPTION_RE.match(clean):
            continue

        in_side_y = (
            cand.y0 - _SIDE_CAPTION_VERTICAL_TOLERANCE_PTS
            <= by0
            <= cand.y1 + _SIDE_CAPTION_VERTICAL_TOLERANCE_PTS
        )
        if in_side_y and bx1 <= cand.x0 + 8.0 and (cand.x0 - bx1) <= _SIDE_CAPTION_MAX_DISTANCE_PTS:
            score = max(0.0, cand.x0 - bx1) + 0.1 * abs(by0 - cand.y0)
            side.append((score, "left", block))
            continue
        if in_side_y and bx0 >= cand.x1 - 8.0 and (bx0 - cand.x1) <= _SIDE_CAPTION_MAX_DISTANCE_PTS:
            score = max(0.0, bx0 - cand.x1) + 0.1 * abs(by0 - cand.y0)
            side.append((score, "right", block))
            continue

        horiz_overlap = min(cand.x1, bx1) - max(cand.x0, bx0)
        if horiz_overlap < -48.0:
            continue
        if by0 >= cand.y1 - 8.0 and (by0 - cand.y1) <= _CAPTION_MAX_DISTANCE_PTS:
            below.append((max(0.0, by0 - cand.y1), "below", block))
        elif cand.y0 >= by1 - 8.0 and (cand.y0 - by1) <= _CAPTION_MAX_DISTANCE_PTS:
            above.append((max(0.0, cand.y0 - by1), "above", block))

    chosen: CaptionHit | None = None
    if below:
        chosen = min(below, key=lambda item: item[0])
    elif side:
        chosen = min(side, key=lambda item: item[0])
    elif above:
        chosen = min(above, key=lambda item: item[0])
    if chosen is None:
        return None
    _score, placement, seed = chosen
    return _stitch_caption_lines(seed, text_blocks, placement=placement, cand=cand)


def _extract_table_rects(page: Any) -> list[tuple[float, float, float, float]]:
    if not hasattr(page, "find_tables"):
        return []
    try:
        finder = page.find_tables()
        tables = getattr(finder, "tables", None) or []
        rects: list[tuple[float, float, float, float]] = []
        for table in tables:
            bbox = getattr(table, "bbox", None)
            if bbox is not None and len(bbox) == 4:
                rects.append((float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])))
        return rects
    except Exception as exc:
        _logger.debug("figure_table_detection_failed", error=str(exc))
        return []


def _extract_text_blocks(page: Any) -> list[tuple[float, float, float, float, str]]:
    try:
        raw_blocks = page.get_text("blocks") or []
    except Exception as exc:
        _logger.debug("figure_text_blocks_failed", error=str(exc))
        return []
    blocks: list[tuple[float, float, float, float, str]] = []
    for block in raw_blocks:
        if len(block) < 7 or int(block[6]) != 0:
            continue
        text = str(block[4] or "").strip()
        if text:
            blocks.append(
                (float(block[0]), float(block[1]), float(block[2]), float(block[3]), text)
            )
    return blocks


def _render_jpeg_thumbnail(
    page: Any,
    cand: _RectCandidate,
    *,
    max_edge_px: int,
    max_bytes: int,
) -> tuple[bytes, int, int]:
    clip = cast(Any, pymupdf).Rect(cand.x0, cand.y0, cand.x1, cand.y1)
    longest_pts = max(cand.width, cand.height, 1.0)
    scale = min(_BASE_DPI / 72.0, float(max_edge_px) / longest_pts)
    scale = max(0.2, scale)

    best_bytes = b""
    best_w = 1
    best_h = 1
    for _resize_attempt in range(4):
        matrix = cast(Any, pymupdf).Matrix(scale, scale)
        pix = page.get_pixmap(clip=clip, matrix=matrix, alpha=False)
        if max(int(pix.width), int(pix.height)) > max_edge_px:
            adjusted = scale * (float(max_edge_px) / float(max(int(pix.width), int(pix.height))))
            matrix = cast(Any, pymupdf).Matrix(adjusted, adjusted)
            pix = page.get_pixmap(clip=clip, matrix=matrix, alpha=False)
        best_w = max(1, int(pix.width))
        best_h = max(1, int(pix.height))
        for quality in _JPEG_QUALITIES:
            encoded = bytes(pix.tobytes("jpg", jpg_quality=quality))
            best_bytes = encoded
            if len(encoded) <= max_bytes:
                return encoded, best_w, best_h
        scale *= 0.8
    return best_bytes, best_w, best_h


def _collect_page_rasters(
    doc: Any,
    page: Any,
    *,
    page_num: int,
    bounds: tuple[float, float, float, float],
    page_size: tuple[float, float],
    xref_pages: dict[int, set[int]],
    xref_raw_hash: dict[int, str],
    raw_hash_pages: dict[str, set[int]],
) -> list[_RectCandidate]:
    """Enumerate raster image rects on a page and track repeated xref / raw-stream hashes."""
    page_x0, page_y0, page_x1, page_y1 = bounds
    page_w, page_h = page_size
    rasters: list[_RectCandidate] = []
    try:
        images = page.get_images(full=True) or []
    except Exception as exc:
        _logger.debug("figure_get_images_failed", page_number=page_num, error=str(exc))
        return rasters

    for img in images:
        xref = int(img[0])
        try:
            rects = page.get_image_rects(xref) or []
        except Exception as exc:
            _logger.debug(
                "figure_get_image_rects_failed",
                page_number=page_num,
                xref=xref,
                error=str(exc),
            )
            continue
        kept_any = False
        for r in rects:
            cand = _RectCandidate(
                page_number=page_num,
                x0=max(page_x0, float(r.x0)),
                y0=max(page_y0, float(r.y0)),
                x1=min(page_x1, float(r.x1)),
                y1=min(page_y1, float(r.y1)),
                source_type="raster",
                xref=xref,
            )
            rasters.append(cand)
            if (
                cand.width >= _MIN_SIDE_PTS
                and cand.height >= _MIN_SIDE_PTS
                and not (
                    cand.width > page_w * _FULL_PAGE_RATIO
                    and cand.height > page_h * _FULL_PAGE_RATIO
                )
            ):
                kept_any = True
        if not kept_any:
            continue
        xref_pages.setdefault(xref, set()).add(page_num)
        if xref not in xref_raw_hash and len(xref_pages[xref]) <= _MAX_REPEAT_PAGES:
            try:
                extracted = doc.extract_image(xref)
                raw_img_bytes = extracted.get("image") if isinstance(extracted, dict) else None
                if isinstance(raw_img_bytes, (bytes, bytearray)) and raw_img_bytes:
                    xref_raw_hash[xref] = hashlib.sha256(raw_img_bytes).hexdigest()
            except Exception as exc:
                _logger.debug("figure_extract_image_failed", xref=xref, error=str(exc))
        raw_digest = xref_raw_hash.get(xref)
        if raw_digest is not None:
            raw_hash_pages.setdefault(raw_digest, set()).add(page_num)
    return rasters


def _collect_page_vectors(
    page: Any,
    *,
    page_num: int,
    bounds: tuple[float, float, float, float],
) -> list[_RectCandidate]:
    """Enumerate clustered vector drawing rects clipped to page bounds."""
    if not hasattr(page, "cluster_drawings"):
        return []
    page_x0, page_y0, page_x1, page_y1 = bounds
    try:
        clusters = page.cluster_drawings() or []
    except Exception as exc:
        _logger.debug("figure_cluster_drawings_failed", page_number=page_num, error=str(exc))
        return []
    return [
        _RectCandidate(
            page_number=page_num,
            x0=max(page_x0, float(c.x0)),
            y0=max(page_y0, float(c.y0)),
            x1=min(page_x1, float(c.x1)),
            y1=min(page_y1, float(c.y1)),
            source_type="vector",
        )
        for c in clusters
    ]


def _gather_page_candidates(
    doc: Any,
) -> tuple[
    dict[int, list[_RectCandidate]], dict[int, list[tuple[float, float, float, float, str]]]
]:
    """Collect filtered raster/vector candidate rects across all pages."""
    xref_pages: dict[int, set[int]] = {}
    raw_hash_pages: dict[str, set[int]] = {}
    xref_raw_hash: dict[int, str] = {}
    page_rasters: dict[int, list[_RectCandidate]] = {}
    page_vectors: dict[int, list[_RectCandidate]] = {}
    page_text_blocks: dict[int, list[tuple[float, float, float, float, str]]] = {}
    page_tables: dict[int, list[tuple[float, float, float, float]]] = {}
    page_sizes: dict[int, tuple[float, float]] = {}

    for zero_idx in range(int(doc.page_count)):
        page_num = zero_idx + 1
        page = doc[zero_idx]
        rect = page.rect
        bounds = (float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1))
        page_size = (float(rect.width), float(rect.height))
        page_sizes[page_num] = page_size
        page_tables[page_num] = _extract_table_rects(page)
        page_text_blocks[page_num] = _extract_text_blocks(page)
        page_rasters[page_num] = _collect_page_rasters(
            doc,
            page,
            page_num=page_num,
            bounds=bounds,
            page_size=page_size,
            xref_pages=xref_pages,
            xref_raw_hash=xref_raw_hash,
            raw_hash_pages=raw_hash_pages,
        )
        page_vectors[page_num] = _collect_page_vectors(page, page_num=page_num, bounds=bounds)

    repeated_raw_hashes = {
        digest for digest, pages in raw_hash_pages.items() if len(pages) > _MAX_REPEAT_PAGES
    }
    repeated_xrefs = {
        xref for xref, pages in xref_pages.items() if len(pages) > _MAX_REPEAT_PAGES
    } | {xref for xref, digest in xref_raw_hash.items() if digest in repeated_raw_hashes}
    filtered_by_page: dict[int, list[_RectCandidate]] = {}

    for page_num, (page_w, page_h) in page_sizes.items():
        tables = page_tables[page_num]
        raw_items: list[_RectCandidate] = [
            item
            for item in page_rasters[page_num]
            if item.xref is None or item.xref not in repeated_xrefs
        ]
        raw_items.extend(page_vectors[page_num])

        sized: list[_RectCandidate] = []
        for item in raw_items:
            if item.width < _MIN_SIDE_PTS or item.height < _MIN_SIDE_PTS:
                continue
            if item.width > page_w * _FULL_PAGE_RATIO and item.height > page_h * _FULL_PAGE_RATIO:
                continue
            if _overlaps_table(item, tables):
                continue
            sized.append(item)

        merged = _merge_candidates(sized)
        filtered_by_page[page_num] = [
            item
            for item in merged
            if not (
                item.width > page_w * _FULL_PAGE_RATIO and item.height > page_h * _FULL_PAGE_RATIO
            )
            and not _overlaps_table(item, tables)
        ]

    return filtered_by_page, page_text_blocks


def extract_pdf_figures(
    doc: Any,
    *,
    max_figures: int = 12,
    max_edge_px: int = 600,
    max_bytes_per_figure: int = 40_960,
) -> list[FigureDraft]:
    """Extract up to ``max_figures`` filtered raster/vector diagrams as JPEG thumbnails."""
    if int(doc.page_count) <= 0 or max_figures <= 0:
        return []

    candidates_by_page, text_blocks_by_page = _gather_page_candidates(doc)
    encoded_items: list[_EncodedCandidate] = []
    hash_pages: dict[str, set[int]] = {}

    for page_num in sorted(candidates_by_page):
        page = doc[page_num - 1]
        text_blocks = text_blocks_by_page.get(page_num, [])
        seen_hashes_on_page: set[str] = set()
        for cand in candidates_by_page[page_num]:
            try:
                img_bytes, width, height = _render_jpeg_thumbnail(
                    page,
                    cand,
                    max_edge_px=max_edge_px,
                    max_bytes=max_bytes_per_figure,
                )
            except Exception as exc:
                _logger.debug("figure_render_failed", page_number=page_num, error=str(exc))
                continue
            if not img_bytes:
                continue
            digest = hashlib.sha256(img_bytes).hexdigest()
            if digest in seen_hashes_on_page:
                continue
            seen_hashes_on_page.add(digest)
            hash_pages.setdefault(digest, set()).add(page_num)
            caption = _find_nearby_caption(cand, text_blocks)
            encoded_items.append(
                _EncodedCandidate(
                    page_number=page_num,
                    x0=cand.x0,
                    y0=cand.y0,
                    source_type=cand.source_type,
                    area=cand.area,
                    nearby_caption=caption,
                    image_sha256=digest,
                    image_bytes=img_bytes,
                    width=width,
                    height=height,
                )
            )

    repeated_hashes = {
        digest for digest, pages in hash_pages.items() if len(pages) > _MAX_REPEAT_PAGES
    }
    # Drop logos appearing on >2 pages; for duplicate SHA-256 on 2 pages keep 1 (prefer captioned).
    best_by_hash: dict[str, _EncodedCandidate] = {}
    for item in encoded_items:
        if item.image_sha256 in repeated_hashes:
            continue
        existing = best_by_hash.get(item.image_sha256)
        if existing is None or (item.nearby_caption and not existing.nearby_caption):
            best_by_hash[item.image_sha256] = item
    unique_items = list(best_by_hash.values())

    # Prefer captioned diagrams, then largest bounding-box area.
    unique_items.sort(
        key=lambda item: (
            0 if item.nearby_caption else 1,
            -item.area,
            item.page_number,
            item.y0,
            item.x0,
        )
    )
    selected = unique_items[:max_figures]
    selected.sort(key=lambda item: (item.page_number, item.y0, item.x0))

    per_page_counter: dict[int, int] = {}
    drafts: list[FigureDraft] = []
    for item in selected:
        idx = per_page_counter.get(item.page_number, 0) + 1
        per_page_counter[item.page_number] = idx
        drafts.append(
            FigureDraft(
                figure_id=f"FIG-{item.page_number}-{idx}",
                page_number=item.page_number,
                source_type=item.source_type,
                image_sha256=item.image_sha256,
                media_type="image/jpeg",
                image_bytes=item.image_bytes,
                width=item.width,
                height=item.height,
                nearby_caption=item.nearby_caption,
            )
        )
    return drafts
