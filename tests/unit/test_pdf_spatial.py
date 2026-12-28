"""Unit tests for spatial PDF header/footer detection and in-memory PyMuPDF redaction."""

from collections.abc import Sequence
from typing import Any, cast

import pymupdf

from chunk_me.services.pdf_spatial import (
    MarginBlock,
    detect_repeating_margin_blocks,
    extract_spatial_cleaned_pdf,
    normalize_margin_text,
)


def _make_synthetic_pdf(pages: Sequence[tuple[str | None, str | None, str]]) -> bytes:
    """Build a synthetic multi-page PDF with optional top header, bottom footer, and body."""
    doc: Any = cast(Any, pymupdf).open()
    try:
        for header, footer, body in pages:
            page = doc.new_page(width=595, height=842)
            if header:
                page.insert_text((50, 42), header, fontsize=10)
            if body:
                page.insert_text((50, 180), body, fontsize=11)
            if footer:
                page.insert_text((50, 792), footer, fontsize=10)
        return bytes(doc.tobytes())
    finally:
        doc.close()


def test_detect_repeating_margin_blocks_handles_chapter_changes_and_page_numbers() -> None:
    """10-page sliding windows catch chapter-shifting headers with masked page numbers."""
    blocks: list[MarginBlock] = []
    for p in range(12):
        chapter = "Chapter 1: Architecture" if p < 6 else "Chapter 2: Deployment"
        blocks.append(
            MarginBlock(
                page_index=p,
                x0=50.0,
                y0=28.0,
                x1=240.0,
                y1=45.0,
                page_width=600.0,
                page_height=800.0,
                text=chapter,
            )
        )
        blocks.append(
            MarginBlock(
                page_index=p,
                x0=50.0,
                y0=755.0,
                x1=160.0,
                y1=772.0,
                page_width=600.0,
                page_height=800.0,
                text=f"Page {p + 1} of 12",
            )
        )
        # Body text outside margin bands must never be matched.
        blocks.append(
            MarginBlock(
                page_index=p,
                x0=50.0,
                y0=200.0,
                x1=500.0,
                y1=230.0,
                page_width=600.0,
                page_height=800.0,
                text=f"Body paragraph on page {p + 1}",
            )
        )

    matched = detect_repeating_margin_blocks(blocks, page_count=12)
    matched_texts = {m.text for m in matched}
    assert "Chapter 1: Architecture" in matched_texts
    assert "Chapter 2: Deployment" in matched_texts
    assert any(normalize_margin_text(t) == "Page # of #" for t in matched_texts)
    assert all(not m.text.startswith("Body paragraph") for m in matched)


def test_detect_repeating_margin_blocks_enforces_safety_guards() -> None:
    """Long prose, tall blocks, unique headings, and unique table rows in margins stay safe."""
    blocks: list[MarginBlock] = []
    for p in range(6):
        # 1. Legitimate repeating footer
        blocks.append(
            MarginBlock(
                page_index=p,
                x0=50.0,
                y0=760.0,
                x1=200.0,
                y1=776.0,
                page_width=600.0,
                page_height=800.0,
                text="Confidential Manual",
            )
        )
        # 2. Long body paragraph (> 160 chars) positioned in top band -> must NOT strip
        blocks.append(
            MarginBlock(
                page_index=p,
                x0=50.0,
                y0=40.0,
                x1=540.0,
                y1=85.0,
                page_width=600.0,
                page_height=800.0,
                text="Long body paragraph content " * 8,
            )
        )
        # 3. Tall block (> 40% page height) -> must NOT strip
        blocks.append(
            MarginBlock(
                page_index=p,
                x0=50.0,
                y0=50.0,
                x1=540.0,
                y1=450.0,
                page_width=600.0,
                page_height=800.0,
                text="Tall sidebar",
            )
        )
        # 4. Unique numbered heading near top margin -> must NOT strip
        blocks.append(
            MarginBlock(
                page_index=p,
                x0=50.0,
                y0=75.0,
                x1=250.0,
                y1=92.0,
                page_width=600.0,
                page_height=800.0,
                text=f"1.{p + 1} Unique Section Title {chr(65 + p)}",
            )
        )
        # 5. Unique multi-column table row near top margin -> must NOT strip
        pin_roles = ["UART_TX", "UART_RX", "I2C_SDA", "I2C_SCL", "SPI_CS", "PWM_OUT"]
        blocks.append(
            MarginBlock(
                page_index=p,
                x0=50.0,
                y0=88.0,
                x1=450.0,
                y1=98.0,
                page_width=600.0,
                page_height=800.0,
                text=f"GPIO{p + 10}    {pin_roles[p]}    3.3V",
            )
        )

    matched = detect_repeating_margin_blocks(blocks, page_count=6)
    assert len(matched) == 6
    assert all(m.text == "Confidential Manual" for m in matched)


def test_extract_spatial_cleaned_pdf_redacts_headers_and_preserves_body() -> None:
    """In-memory PyMuPDF redaction removes repeating headers/footers and updates page_map."""
    pages = [
        (
            "ACME Hardware Datasheet",
            f"Page {i + 1} of 4",
            f"Section {i + 1} discusses GPIO pin {i + 10} electrical ratings.",
        )
        for i in range(4)
    ]
    pdf_bytes = _make_synthetic_pdf(pages)
    result = extract_spatial_cleaned_pdf(pdf_bytes, page_count=4)

    assert result.header_footer_blocks_stripped >= 4
    assert result.cleaned_raw_text is not None
    assert "ACME Hardware Datasheet" not in result.cleaned_raw_text
    assert "Page 1 of 4" not in result.cleaned_raw_text
    assert "GPIO pin 10" in result.cleaned_raw_text
    assert "GPIO pin 13" in result.cleaned_raw_text
    assert result.cleaned_page_map is not None
    assert len(result.cleaned_page_map) == 4
    assert result.header_footer_samples


def test_extract_spatial_cleaned_pdf_returns_none_when_no_headers_detected() -> None:
    """Short (<4 page) or header-free PDFs at 1-inch margins skip cleaning cleanly."""
    short_pdf = _make_synthetic_pdf(
        [("Header", "Footer", "Page 1 body"), ("Header", "Footer", "Page 2 body")]
    )
    res_short = extract_spatial_cleaned_pdf(short_pdf, page_count=2)
    assert res_short.cleaned_raw_text is None
    assert res_short.cleaned_page_map is None
    assert res_short.header_footer_blocks_stripped == 0

    topics = [
        "Introduction to asynchronous database migrations and index safety",
        "Overview of pgvector cosine distance scaling across shards",
        "Configuring structured telemetry spans with Langfuse tracers",
        "Evaluating retrieval recall deltas across parent child windows",
    ]
    doc: Any = cast(Any, pymupdf).open()
    try:
        for topic in topics:
            page = doc.new_page(width=612, height=792)
            page.insert_text((72, 72), topic, fontsize=11)
        clean_pdf = bytes(doc.tobytes())
    finally:
        doc.close()

    res_clean = extract_spatial_cleaned_pdf(clean_pdf, page_count=4)
    assert res_clean.cleaned_raw_text is None
    assert res_clean.cleaned_page_map is None
    assert res_clean.header_footer_blocks_stripped == 0


def test_detect_repeating_margin_blocks_preserves_unique_body_lines_at_standard_margins() -> None:
    """Unique short body paragraphs at standard 1-inch margins must never be mass-redacted."""
    topics = [
        "Introduction to asynchronous database migrations and index safety",
        "Overview of pgvector cosine distance scaling across shards",
        "Configuring structured telemetry spans with Langfuse tracers",
        "Evaluating retrieval recall deltas across parent child windows",
        "Handling backpressure inside bounded asyncio worker queues",
        "Benchmarking quantized reranker throughput on CPU instances",
    ]
    blocks = [
        MarginBlock(
            page_index=idx,
            x0=72.0,
            y0=72.0,
            x1=520.0,
            y1=92.0,
            page_width=612.0,
            page_height=792.0,
            text=topic,
        )
        for idx, topic in enumerate(topics)
    ]
    assert detect_repeating_margin_blocks(blocks, page_count=6) == []


def test_detect_repeating_margin_blocks_skips_oversized_windows() -> None:
    """Windows exceeding the block cap skip O(N^2) DBSCAN safely without allocating."""
    blocks = [
        MarginBlock(
            page_index=idx % 4,
            x0=50.0,
            y0=28.0,
            x1=200.0,
            y1=42.0,
            page_width=600.0,
            page_height=800.0,
            text="Repeated header",
        )
        for idx in range(520)
    ]
    assert detect_repeating_margin_blocks(blocks, page_count=4) == []
