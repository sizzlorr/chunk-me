"""Asynchronous document parser for digital PDF, Markdown, and plain text files."""

import asyncio
import hashlib
from pathlib import Path
from typing import Any, Final, cast

import pymupdf
import pymupdf4llm

from chunk_me.schemas.documents import PageSpan, ParseResult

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
    return text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").strip()


def _parse_pdf_sync(content: bytes, *, max_pages: int = 250) -> tuple[str, list[PageSpan], int]:
    """Extract normalized per-page Markdown and character offsets from a PDF payload."""
    try:
        doc: Any = cast(Any, pymupdf).open(stream=content, filetype="pdf")
    except Exception as exc:
        raise UnparseableDocumentError(f"Could not open PDF document: {exc}") from exc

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
    except DocumentParseError:
        raise
    except Exception as exc:
        raise UnparseableDocumentError(f"Failed to extract text from PDF: {exc}") from exc
    finally:
        doc.close()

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
        page_text = _normalize_text(raw_page_text)
        if not page_text:
            continue

        if parts:
            cursor += 2  # separator "\n\n"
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

    joined = "\n\n".join(parts)
    if not joined:
        raise ScannedPdfNotSupportedError()

    return joined, page_map, page_count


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

        if extension == ".pdf":
            try:
                async with asyncio.timeout(self._parse_timeout_seconds):
                    raw_text, page_map, page_count = await asyncio.to_thread(
                        _parse_pdf_sync,
                        content,
                        max_pages=self._max_pages,
                    )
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
            page_map=page_map,
            page_count=page_count,
        )
