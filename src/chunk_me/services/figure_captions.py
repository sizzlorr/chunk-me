"""Caption geometry matching and multi-line stitching helpers for PDF figure extraction."""

import re
from typing import Literal, Protocol

CAPTION_RE = re.compile(
    r"^\s*(?:figure|fig\.|diagram|chart|schematic)(?:\s+\d+[a-z]?)?\s*[:.\-\u2013\u2014]?\s+[A-Za-z0-9\"'(].*",
    re.IGNORECASE,
)
CAPTION_STOP_RE = re.compile(
    r"^\s*(?:figure|fig\.|diagram|chart|schematic|table|chapter|appendix)\b",
    re.IGNORECASE,
)

CAPTION_MAX_DISTANCE_PTS = 72.0
SIDE_CAPTION_MAX_DISTANCE_PTS = 72.0
SIDE_CAPTION_VERTICAL_TOLERANCE_PTS = 16.0
CAPTION_MAX_LINES = 8
CAPTION_MAX_CHARS = 240

CaptionPlacement = Literal["below", "above", "left", "right"]
TextBlock = tuple[float, float, float, float, str]


class CaptionRect(Protocol):
    """Minimal bounding-box protocol for caption proximity matching."""

    @property
    def x0(self) -> float: ...

    @property
    def y0(self) -> float: ...

    @property
    def x1(self) -> float: ...

    @property
    def y1(self) -> float: ...


def join_caption_parts(parts: list[str]) -> str:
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


def matches_caption_column(
    block: TextBlock,
    seed: TextBlock,
    *,
    placement: CaptionPlacement,
    cand: CaptionRect,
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


def stitch_caption_lines(
    seed: TextBlock,
    text_blocks: list[TextBlock],
    *,
    placement: CaptionPlacement,
    cand: CaptionRect,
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
            if b[1] >= sy0 and matches_caption_column(b, seed, placement=placement, cand=cand)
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
        if not clean or CAPTION_STOP_RE.match(clean):
            break
        parts.append(clean)
        cur_y1 = max(cur_y1, by1)
        if len(parts) >= CAPTION_MAX_LINES:
            break

    return join_caption_parts(parts)[:CAPTION_MAX_CHARS]


def find_nearby_caption(
    cand: CaptionRect,
    text_blocks: list[TextBlock],
) -> str | None:
    """Locate and stitch the nearest Figure/Diagram caption surrounding ``cand``."""
    CaptionHit = tuple[float, CaptionPlacement, TextBlock]

    below: list[CaptionHit] = []
    side: list[CaptionHit] = []
    above: list[CaptionHit] = []

    for block in text_blocks:
        bx0, by0, bx1, by1, text = block
        clean = " ".join(text.split())
        if not clean or not CAPTION_RE.match(clean):
            continue

        in_side_y = (
            cand.y0 - SIDE_CAPTION_VERTICAL_TOLERANCE_PTS
            <= by0
            <= cand.y1 + SIDE_CAPTION_VERTICAL_TOLERANCE_PTS
        )
        if in_side_y and bx1 <= cand.x0 + 8.0 and (cand.x0 - bx1) <= SIDE_CAPTION_MAX_DISTANCE_PTS:
            score = max(0.0, cand.x0 - bx1) + 0.1 * abs(by0 - cand.y0)
            side.append((score, "left", block))
            continue
        if in_side_y and bx0 >= cand.x1 - 8.0 and (bx0 - cand.x1) <= SIDE_CAPTION_MAX_DISTANCE_PTS:
            score = max(0.0, bx0 - cand.x1) + 0.1 * abs(by0 - cand.y0)
            side.append((score, "right", block))
            continue

        horiz_overlap = min(cand.x1, bx1) - max(cand.x0, bx0)
        if horiz_overlap < -48.0:
            continue
        if by0 >= cand.y1 - 8.0 and (by0 - cand.y1) <= CAPTION_MAX_DISTANCE_PTS:
            below.append((max(0.0, by0 - cand.y1), "below", block))
        elif cand.y0 >= by1 - 8.0 and (cand.y0 - by1) <= CAPTION_MAX_DISTANCE_PTS:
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
    return stitch_caption_lines(seed, text_blocks, placement=placement, cand=cand)
