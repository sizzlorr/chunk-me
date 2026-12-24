"""Unit tests for offline PyMuPDF raster/vector figure extraction and filtering."""

from typing import Any, cast

import pymupdf

from chunk_me.services.figure_extractor import extract_pdf_figures


def _make_pdf_doc() -> Any:
    return cast(Any, pymupdf).open()


def _make_raster_bytes(width: int, height: int, color: tuple[int, int, int]) -> bytes:
    pix = cast(Any, pymupdf).Pixmap(
        cast(Any, pymupdf).csRGB,
        cast(Any, pymupdf).IRect(0, 0, width, height),
        False,
    )
    pix.clear_with(0)
    pix.set_rect(pix.irect, color)
    return bytes(pix.tobytes("png"))


def test_extract_pdf_figures_detects_vector_diagram_and_nearby_caption() -> None:
    """Vector schematic cluster >=120pt with nearby Figure caption is extracted as JPEG."""
    doc = _make_pdf_doc()
    try:
        page = doc.new_page(width=612, height=792)
        # Draw a composite vector diagram (180x160 pts)
        page.draw_rect(cast(Any, pymupdf).Rect(100, 120, 280, 280), color=(0, 0, 0), width=2)
        page.draw_line(
            cast(Any, pymupdf).Point(100, 120),
            cast(Any, pymupdf).Point(280, 280),
            color=(0.2, 0.4, 0.8),
            width=2,
        )
        page.draw_circle(cast(Any, pymupdf).Point(190, 200), 35, color=(0.8, 0.2, 0.2), width=2)
        page.insert_text(
            cast(Any, pymupdf).Point(100, 305),
            "Figure 11: Power distribution wiring schematic.",
            fontsize=11,
        )

        figures = extract_pdf_figures(doc)
        assert len(figures) == 1
        fig = figures[0]
        assert fig.figure_id == "FIG-1-1"
        assert fig.page_number == 1
        assert fig.source_type == "vector"
        assert fig.media_type == "image/jpeg"
        assert fig.nearby_caption is not None
        assert "Figure 11" in fig.nearby_caption
        assert len(fig.image_bytes) > 0
        assert len(fig.image_bytes) <= 40_960
        assert max(fig.width, fig.height) <= 600
        assert len(fig.image_sha256) == 64
    finally:
        doc.close()


def test_extract_pdf_figures_filters_small_icons_full_page_and_repeated_logos() -> None:
    """Tiny icons (<120pt), >90% background fills, and logos on >2 pages are excluded."""
    doc = _make_pdf_doc()
    try:
        logo_bytes = _make_raster_bytes(200, 200, (120, 30, 30))
        icon_bytes = _make_raster_bytes(100, 100, (30, 120, 30))
        bg_bytes = _make_raster_bytes(590, 770, (240, 240, 245))
        diagram_bytes = _make_raster_bytes(260, 200, (20, 80, 180))

        for page_idx in range(3):
            page = doc.new_page(width=612, height=792)
            # Repeated logo (150x150) on all 3 pages -> must be dropped
            page.insert_image(cast(Any, pymupdf).Rect(20, 20, 170, 170), stream=logo_bytes)
            if page_idx == 0:
                # Tiny icon (80x80) -> must be dropped
                page.insert_image(cast(Any, pymupdf).Rect(400, 40, 480, 120), stream=icon_bytes)
                # Full-page fill (>90%) -> must be dropped
                page.insert_image(cast(Any, pymupdf).Rect(10, 10, 600, 780), stream=bg_bytes)
            if page_idx == 1:
                # Valid unique raster diagram (260x200) -> must be kept
                page.insert_image(
                    cast(Any, pymupdf).Rect(120, 260, 380, 460),
                    stream=diagram_bytes,
                )
                page.insert_text(
                    cast(Any, pymupdf).Point(120, 485),
                    "Fig. 2: Pinout block diagram",
                    fontsize=11,
                )

        figures = extract_pdf_figures(doc)
        assert len(figures) == 1
        assert figures[0].page_number == 2
        assert figures[0].source_type == "raster"
        assert figures[0].figure_id == "FIG-2-1"
        assert figures[0].nearby_caption is not None
        assert "Fig. 2" in figures[0].nearby_caption
    finally:
        doc.close()


def test_extract_pdf_figures_caps_at_12_and_prefers_captioned_figures() -> None:
    """Extraction caps at max_figures=12, preferring captioned diagrams and sorting by page."""
    doc = _make_pdf_doc()
    try:
        for page_idx in range(15):
            page = doc.new_page(width=612, height=792)
            # Distinct color per page so SHA-256 differs across pages
            color = ((page_idx * 17) % 255, (page_idx * 31) % 255, (page_idx * 47) % 255)
            page.draw_rect(
                cast(Any, pymupdf).Rect(100, 120, 260 + (page_idx % 5) * 10, 280),
                color=(0, 0, 0),
                fill=(color[0] / 255.0, color[1] / 255.0, color[2] / 255.0),
                width=2,
            )
            if page_idx == 14:
                page.insert_text(
                    cast(Any, pymupdf).Point(100, 305),
                    "Figure 15: Must be retained despite late page.",
                    fontsize=11,
                )

        figures = extract_pdf_figures(doc, max_figures=12, max_edge_px=600)
        assert len(figures) == 12
        assert figures[-1].page_number == 15
        assert figures[-1].nearby_caption is not None
        assert "Figure 15" in figures[-1].nearby_caption
        assert [f.page_number for f in figures] == sorted(f.page_number for f in figures)
        assert all(len(f.image_bytes) <= 40_960 for f in figures)
        assert all(max(f.width, f.height) <= 600 for f in figures)
    finally:
        doc.close()


def test_extract_pdf_figures_excludes_table_overlapping_vector_boxes() -> None:
    """Vector grid lines forming a detected table bbox are not extracted as figures."""
    doc = _make_pdf_doc()
    try:
        page = doc.new_page(width=612, height=792)
        # Draw a 3x3 bordered table (240x160 pts) with text inside each cell
        xs = [80, 160, 240, 320]
        ys = [100, 150, 200, 250]
        for x in xs:
            page.draw_line(
                cast(Any, pymupdf).Point(x, ys[0]),
                cast(Any, pymupdf).Point(x, ys[-1]),
                width=1,
            )
        for y in ys:
            page.draw_line(
                cast(Any, pymupdf).Point(xs[0], y),
                cast(Any, pymupdf).Point(xs[-1], y),
                width=1,
            )
        for row_idx in range(3):
            for col_idx in range(3):
                page.insert_text(
                    cast(Any, pymupdf).Point(xs[col_idx] + 10, ys[row_idx] + 28),
                    f"R{row_idx}C{col_idx}",
                    fontsize=10,
                )

        figures = extract_pdf_figures(doc)
        assert figures == []
    finally:
        doc.close()


def test_extract_pdf_figures_deduplicates_two_page_duplicate_preferring_captioned() -> None:
    """Identical image_sha256 across 2 pages collapses to 1 figure, preferring captioned copy."""
    doc = _make_pdf_doc()
    try:
        shared_bytes = _make_raster_bytes(220, 180, (40, 100, 160))
        page1 = doc.new_page(width=612, height=792)
        page1.insert_image(cast(Any, pymupdf).Rect(120, 200, 340, 380), stream=shared_bytes)
        page2 = doc.new_page(width=612, height=792)
        page2.insert_image(cast(Any, pymupdf).Rect(120, 200, 340, 380), stream=shared_bytes)
        page2.insert_text(
            cast(Any, pymupdf).Point(120, 405),
            "Figure 2: Canonical captioned copy.",
            fontsize=11,
        )

        figures = extract_pdf_figures(doc)
        assert len(figures) == 1
        assert figures[0].page_number == 2
        assert figures[0].nearby_caption is not None
        assert "Figure 2" in figures[0].nearby_caption
    finally:
        doc.close()


def test_extract_pdf_figures_stitches_multiline_left_margin_caption() -> None:
    """Wrapped left-margin captions stitch across lines (preserving hyphens) and skip bare refs."""
    doc = _make_pdf_doc()
    try:
        page = doc.new_page(width=612, height=792)
        img_bytes = _make_raster_bytes(320, 220, (30, 90, 150))
        # Bare inline reference above figure must NOT be chosen as caption.
        page.insert_text(cast(Any, pymupdf).Point(115, 240), "Figure 1.", fontsize=9)
        page.insert_image(cast(Any, pymupdf).Rect(115, 260, 435, 480), stream=img_bytes)
        # Body prose interleaved vertically between left-margin caption lines.
        page.insert_text(
            cast(Any, pymupdf).Point(115, 500),
            "Body paragraph below figure.",
            fontsize=9,
        )
        # 4-line wrapped left-margin caption with a hyphenated word break.
        margin_lines = [
            (268, "Figure 12. Wiring two"),
            (278, "of the Pico-"),
            (288, "series ports together."),
            (298, "Wire UART0 TX to RX."),
        ]
        for y, text in margin_lines:
            page.insert_text(cast(Any, pymupdf).Point(45, y), text, fontsize=6)

        figures = extract_pdf_figures(doc)
        assert len(figures) == 1
        cap = figures[0].nearby_caption
        assert cap is not None
        assert (
            cap == "Figure 12. Wiring two of the Pico-series ports together. Wire UART0 TX to RX."
        )
    finally:
        doc.close()


def test_extract_pdf_figures_stitches_multiline_below_caption() -> None:
    """Wrapped bottom captions stitch consecutive lines while stopping before body paragraphs."""
    doc = _make_pdf_doc()
    try:
        page = doc.new_page(width=612, height=792)
        img_bytes = _make_raster_bytes(280, 180, (50, 120, 70))
        page.insert_image(cast(Any, pymupdf).Rect(120, 120, 400, 300), stream=img_bytes)
        page.insert_text(
            cast(Any, pymupdf).Point(120, 318),
            "Figure 4: Block diagram of the",
            fontsize=9,
        )
        page.insert_text(
            cast(Any, pymupdf).Point(120, 330),
            "sensor readout pipeline.",
            fontsize=9,
        )
        page.insert_text(
            cast(Any, pymupdf).Point(120, 375),
            "This unrelated paragraph must not be appended.",
            fontsize=9,
        )

        figures = extract_pdf_figures(doc)
        assert len(figures) == 1
        cap = figures[0].nearby_caption
        assert cap == "Figure 4: Block diagram of the sensor readout pipeline."
    finally:
        doc.close()


def test_parser_pdf_sync_survives_figure_extraction_error(monkeypatch: Any) -> None:
    """DocumentParser._parse_pdf_sync succeeds with figure_count=0 when extractor raises."""
    from chunk_me.services.parser import _parse_pdf_sync

    doc = _make_pdf_doc()
    try:
        page = doc.new_page(width=612, height=792)
        page.insert_text(cast(Any, pymupdf).Point(72, 72), "Sample digital PDF text.", fontsize=12)
        pdf_bytes = bytes(doc.tobytes())
    finally:
        doc.close()

    def _boom(_doc: Any) -> list[Any]:
        raise RuntimeError("figure extractor boom")

    monkeypatch.setattr("chunk_me.services.parser.extract_pdf_figures", _boom)
    raw_text, _spans, page_count, _spatial, figures = _parse_pdf_sync(pdf_bytes)
    assert page_count == 1
    assert "Sample digital PDF text." in raw_text
    assert figures == []
