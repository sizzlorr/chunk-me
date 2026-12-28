"""Unit tests for DocumentParser across PDF, Markdown, TXT, and error conditions."""

from typing import Any, cast

import pymupdf
import pytest

from chunk_me.services.parser import (
    DocumentParser,
    FileTooLargeError,
    PdfParseTimeoutError,
    PdfTooManyPagesError,
    ScannedPdfNotSupportedError,
    UnparseableDocumentError,
    UnsupportedFileTypeError,
)


def _build_digital_pdf(pages: list[str]) -> bytes:
    """Create a valid in-memory PDF with one text block per page."""
    doc: Any = cast(Any, pymupdf).open()
    try:
        for page_text in pages:
            page = doc.new_page()
            if page_text:
                page.insert_text((72, 72), page_text)
        return bytes(doc.tobytes())
    finally:
        doc.close()


async def test_parse_markdown_and_txt_normalizes_and_hashes() -> None:
    """Markdown and TXT files decode UTF-8 BOM, normalize CRLF, and return SHA-256."""
    parser = DocumentParser()
    payload = b"\xef\xbb\xbf# Title\r\nLine one\rLine two\x00\r\n"

    result = await parser.parse(filename="notes.MD", content=payload)

    assert result.filename == "notes.MD"
    assert result.content_type == "text/markdown"
    assert result.byte_size == len(payload)
    assert len(result.sha256) == 64
    assert result.raw_text == "# Title\nLine one\nLine two"
    assert result.page_map == []
    assert result.page_count == 1


async def test_parse_multipage_digital_pdf_preserves_page_map() -> None:
    """Digital PDF parsing extracts page text and accurate character-offset page spans."""
    pdf_bytes = _build_digital_pdf(
        [
            "Page one introduces ChunkMe retrieval.",
            "Page two covers hybrid RRF fusion.",
        ]
    )
    parser = DocumentParser()

    result = await parser.parse(filename="guide.pdf", content=pdf_bytes)

    assert result.content_type == "application/pdf"
    assert result.page_count == 2
    assert len(result.page_map) == 2
    span1, span2 = result.page_map
    assert span1.page_number == 1
    assert span2.page_number == 2
    assert "ChunkMe retrieval" in result.raw_text[span1.start_char : span1.end_char]
    assert "hybrid RRF fusion" in result.raw_text[span2.start_char : span2.end_char]


async def test_parse_scanned_blank_pdf_raises_422() -> None:
    """Image-only / blank PDFs fail with ScannedPdfNotSupportedError (422)."""
    blank_pdf = _build_digital_pdf([""])
    parser = DocumentParser()

    with pytest.raises(ScannedPdfNotSupportedError) as exc_info:
        await parser.parse(filename="scan.pdf", content=blank_pdf)

    assert exc_info.value.status_code == 422


async def test_parse_rejects_corrupt_empty_oversized_and_unsupported_files() -> None:
    """Verify 415, 413, and 422 validation errors across invalid upload payloads."""
    parser = DocumentParser(max_bytes=64)

    with pytest.raises(UnsupportedFileTypeError) as ext_err:
        await parser.parse(filename="slides.pptx", content=b"hello")
    assert ext_err.value.status_code == 415

    with pytest.raises(UnparseableDocumentError) as empty_err:
        await parser.parse(filename="empty.txt", content=b"")
    assert empty_err.value.status_code == 422

    with pytest.raises(UnparseableDocumentError) as ws_err:
        await parser.parse(filename="blank.md", content=b"   \n\t  ")
    assert ws_err.value.status_code == 422

    with pytest.raises(UnparseableDocumentError) as utf8_err:
        await parser.parse(filename="bad.txt", content=b"\xff\xfe\xfd")
    assert utf8_err.value.status_code == 422

    with pytest.raises(FileTooLargeError) as size_err:
        await parser.parse(filename="big.txt", content=b"a" * 65)
    assert size_err.value.status_code == 413

    with pytest.raises(UnparseableDocumentError) as corrupt_pdf:
        await parser.parse(filename="broken.pdf", content=b"%PDF-corrupt")
    assert corrupt_pdf.value.status_code == 422


async def test_parse_pdf_rejects_excessive_page_count_and_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PDFs exceeding max_pages raise 422 and slow extractions raise 504."""
    pdf_bytes = _build_digital_pdf(["Page 1", "Page 2", "Page 3"])

    capped_parser = DocumentParser(max_pages=2)
    with pytest.raises(PdfTooManyPagesError) as pages_err:
        await capped_parser.parse(filename="long.pdf", content=pdf_bytes)
    assert pages_err.value.status_code == 422

    async def _slow_to_thread(*_args: Any, **_kwargs: Any) -> Any:
        import asyncio

        await asyncio.Event().wait()

    monkeypatch.setattr("chunk_me.services.parser.asyncio.to_thread", _slow_to_thread)
    timeout_parser = DocumentParser(parse_timeout_seconds=0.005)
    with pytest.raises(PdfParseTimeoutError) as timeout_err:
        await timeout_parser.parse(filename="slow.pdf", content=pdf_bytes)
    assert timeout_err.value.status_code == 504


@pytest.mark.parametrize("failing_hook", ["spatial", "figures"])
async def test_parse_pdf_degrades_gracefully_when_optional_extractor_fails(
    monkeypatch: pytest.MonkeyPatch,
    failing_hook: str,
) -> None:
    """Unexpected spatial or figure extraction errors degrade cleanly without failing upload."""
    pdf_bytes = _build_digital_pdf(["Page 1 content."])

    def _boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError(f"Simulated {failing_hook} failure")

    target = (
        "chunk_me.services.parser.extract_spatial_cleaned_pdf"
        if failing_hook == "spatial"
        else "chunk_me.services.parser.extract_pdf_figures"
    )
    monkeypatch.setattr(target, _boom)
    parser = DocumentParser()
    result = await parser.parse(filename="guide.pdf", content=pdf_bytes)

    assert result.page_count == 1
    assert "Page 1 content." in result.raw_text
    if failing_hook == "spatial":
        assert result.cleaned_raw_text is None
        assert result.cleaned_page_map is None
        assert result.header_footer_blocks_stripped == 0
        assert result.header_footer_samples == []
    else:
        assert result.figures == []
