"""Asynchronous document parser for digital PDF, Markdown, and plain text files."""

import asyncio
import hashlib
from pathlib import Path
from typing import Any, Final, cast

import pymupdf
import pymupdf4llm

from chunk_me.core.logging import get_logger
from chunk_me.schemas.documents import FigureDraft, PageSpan, ParseResult
from chunk_me.services.figure_extractor import extract_pdf_figures
from chunk_me.services.pdf_spatial import (
    SpatialCleanupResult,
    assemble_pdf_pages,
    extract_spatial_cleaned_pdf,
    normalize_pdf_page_text,
)

_logger = get_logger(__name__)

_SUPPORTED_EXTENSIONS: Final[dict[str, str]] = {
    ".pdf": "application/pdf",
    ".md": "text/markdown",
    ".txt": "text/plain",
}


class DocumentParseError(Exception):
    """Base domain error raised when an uploaded document cannot be accepted or parsed."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class UnsupportedFileTypeError(DocumentParseError):
    """Raised when the uploaded filename extension is outside (.pdf, .md, .txt)."""

    def __init__(self, extension: str) -> None:
        ext_label = extension or "<none>"
        super().__init__(
            status_code=415,
            detail=f"Unsupported file type '{ext_label}'. Supported formats: .pdf, .md, .txt.",
        )


class FileTooLargeError(DocumentParseError):
    """Raised when an uploaded payload exceeds the configured byte limit."""

    def __init__(self, byte_size: int, max_bytes: int) -> None:
        super().__init__(
            status_code=413,
            detail=(
                f"File size ({byte_size} bytes) exceeds maximum allowed limit ({max_bytes} bytes)."
            ),
        )


class UnparseableDocumentError(DocumentParseError):
    """Raised when a document is empty, corrupt, or invalid UTF-8."""

    def __init__(self, detail: str) -> None:
        super().__init__(status_code=422, detail=detail)


class ScannedPdfNotSupportedError(DocumentParseError):
    """Raised when a PDF contains no extractable text layer (OCR is out of scope)."""

    def __init__(self) -> None:
        super().__init__(
            status_code=422,
            detail=(
                "PDF contains no extractable text. Scanned or image-only PDFs require OCR, "
                "which is not supported."
            ),
        )


class PdfTooManyPagesError(DocumentParseError):
    """Raised when a PDF exceeds the maximum allowed page count."""

    def __init__(self, *, page_count: int, max_pages: int) -> None:
        super().__init__(
            status_code=422,
            detail=(
                f"PDF has {page_count} pages, exceeding the maximum allowed limit "
                f"of {max_pages} pages."
            ),
        )


class PdfParseTimeoutError(DocumentParseError):
    """Raised when PDF text extraction exceeds the configured time budget."""

    def __init__(self) -> None:
        super().__init__(
            status_code=504,
            detail="PDF parsing timed out before completion.",
        )


def _normalize_text(text: str) -> str:
    """Normalize line endings and strip null bytes while preserving document structure."""
    return normalize_pdf_page_text(text)


def _parse_pdf_sync(
    content: bytes,
    *,
    max_pages: int = 250,
) -> tuple[str, list[PageSpan], int, SpatialCleanupResult, list[FigureDraft]]:
    """Extract normalized per-page Markdown, page offsets, spatial cleanup, and figures."""
    try:
        doc: Any = cast(Any, pymupdf).open(stream=content, filetype="pdf")
    except Exception as exc:
        raise UnparseableDocumentError(f"Could not open PDF document: {exc}") from exc

    figures: list[FigureDraft] = []
    try:
        page_count = int(doc.page_count)
        if page_count <= 0:
            raise UnparseableDocumentError("PDF document contains no pages.")
        if page_count > max_pages:
            raise PdfTooManyPagesError(page_count=page_count, max_pages=max_pages)

        raw_chunks: list[dict[str, Any]] = pymupdf4llm.to_markdown(
            doc,
            page_chunks=True,
            write_images=False,
            embed_images=False,
            use_ocr=False,
            show_progress=False,
        )
        try:
            figures = extract_pdf_figures(doc)
        except Exception as exc:
            _logger.warning("pdf_figure_extraction_skipped", error=str(exc))
            figures = []
    except DocumentParseError:
        raise
    except Exception as exc:
        raise UnparseableDocumentError(f"Failed to extract text from PDF: {exc}") from exc
    finally:
        doc.close()

    joined, page_map = assemble_pdf_pages(raw_chunks)
    if not joined:
        raise ScannedPdfNotSupportedError()

    try:
        spatial = extract_spatial_cleaned_pdf(content, page_count=page_count)
    except Exception as exc:
        _logger.warning("pdf_spatial_cleanup_skipped", error=str(exc))
        spatial = SpatialCleanupResult(
            cleaned_raw_text=None,
            cleaned_page_map=None,
            header_footer_blocks_stripped=0,
            header_footer_samples=[],
        )

    return joined, page_map, page_count, spatial, figures


class DocumentParser:
    """Validates and extracts normalized text & page spans from PDF, Markdown, and TXT files."""

    def __init__(
        self,
        max_bytes: int = 10 * 1024 * 1024,
        max_pages: int = 250,
        parse_timeout_seconds: float = 45.0,
    ) -> None:
        self._max_bytes = max_bytes
        self._max_pages = max_pages
        self._parse_timeout_seconds = parse_timeout_seconds

    async def parse(
        self,
        *,
        filename: str,
        content: bytes,
        content_type: str | None = None,
    ) -> ParseResult:
        """Validate size/extension and parse file bytes into a ``ParseResult``."""
        safe_name = Path(filename).name.strip()
        if not safe_name:
            raise UnparseableDocumentError("Filename must not be empty.")

        extension = Path(safe_name).suffix.lower()
        default_content_type = _SUPPORTED_EXTENSIONS.get(extension)
        if default_content_type is None:
            raise UnsupportedFileTypeError(extension)

        byte_size = len(content)
        if byte_size == 0:
            raise UnparseableDocumentError("Uploaded file is empty.")
        if byte_size > self._max_bytes:
            raise FileTooLargeError(byte_size=byte_size, max_bytes=self._max_bytes)

        digest = hashlib.sha256(content).hexdigest()
        resolved_content_type = (
            content_type.strip()
            if content_type and content_type.strip() != "application/octet-stream"
            else default_content_type
        )

        cleaned_raw_text: str | None = None
        cleaned_page_map: list[PageSpan] | None = None
        header_footer_blocks_stripped = 0
        header_footer_samples: list[str] = []
        figures: list[FigureDraft] = []

        if extension == ".pdf":
            try:
                async with asyncio.timeout(self._parse_timeout_seconds):
                    raw_text, page_map, page_count, spatial, figures = await asyncio.to_thread(
                        _parse_pdf_sync,
                        content,
                        max_pages=self._max_pages,
                    )
                cleaned_raw_text = spatial.cleaned_raw_text
                cleaned_page_map = spatial.cleaned_page_map
                header_footer_blocks_stripped = spatial.header_footer_blocks_stripped
                header_footer_samples = spatial.header_footer_samples
            except TimeoutError as exc:
                raise PdfParseTimeoutError() from exc
        else:
            try:
                decoded = content.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise UnparseableDocumentError(
                    "Text and Markdown files must be valid UTF-8."
                ) from exc
            raw_text = _normalize_text(decoded)
            if not raw_text:
                raise UnparseableDocumentError("Document contains no readable text.")
            page_map = []
            page_count = 1

        return ParseResult(
            filename=safe_name[:255],
            content_type=resolved_content_type[:128],
            byte_size=byte_size,
            sha256=digest,
            raw_text=raw_text,
            cleaned_raw_text=cleaned_raw_text,
            page_map=page_map,
            cleaned_page_map=cleaned_page_map,
            page_count=page_count,
            header_footer_blocks_stripped=header_footer_blocks_stripped,
            header_footer_samples=header_footer_samples,
            figures=figures,
            figure_count=len(figures),
        )
