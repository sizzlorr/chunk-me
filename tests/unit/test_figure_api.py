"""Unit tests for authenticated PDF figure image serving and upload persistence."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.api.v1.documents import get_profiler_agent
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.security import create_access_token
from chunk_me.db.models import Document, DocumentFigure
from chunk_me.schemas.chunking import RecursiveConfig
from chunk_me.schemas.documents import FigureDraft, ParseResult
from chunk_me.schemas.profiler import DocumentFeatures, ProfilerRecommendation


async def test_get_document_figure_image_enforces_auth_isolation_and_headers(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """GET /documents/{doc_id}/figures/{fig_id}/image enforces 401/404 and private cache."""
    doc_id = uuid4()
    token, _ = create_access_token(test_settings, role="demo", session_id="sess-fig-owner")
    headers = {"Authorization": f"Bearer {token}"}

    unauth = await async_client.get(f"/api/v1/documents/{doc_id}/figures/FIG-1-1/image")
    assert unauth.status_code == 401

    class _FakeDb:
        def __init__(self, *, doc_found: bool, fig: DocumentFigure | None) -> None:
            self._doc_found = doc_found
            self._fig = fig

        async def scalar(self, _stmt: Any) -> Any:
            if not self._doc_found:
                return None
            return self._fig

    sample_fig = DocumentFigure(
        id=uuid4(),
        document_id=doc_id,
        figure_id="FIG-1-1",
        page_number=1,
        source_type="vector",
        image_sha256="a" * 64,
        media_type="image/jpeg",
        image_bytes=b"\xff\xd8\xff\xe0demo-jpeg",
        width=200,
        height=150,
        nearby_caption="Figure 1: Schematic",
    )

    try:
        # Cross-session / missing document -> 404
        missing_doc_db = _FakeDb(doc_found=False, fig=sample_fig)

        async def _override_missing_doc() -> AsyncIterator[AsyncSession]:
            yield missing_doc_db  # type: ignore[misc]

        test_app.dependency_overrides[get_db_session] = _override_missing_doc
        r404_doc = await async_client.get(
            f"/api/v1/documents/{doc_id}/figures/FIG-1-1/image",
            headers=headers,
        )
        assert r404_doc.status_code == 404

        # Accessible document, missing figure_id -> 404
        missing_fig_db = _FakeDb(doc_found=True, fig=None)

        async def _override_missing_fig() -> AsyncIterator[AsyncSession]:
            yield missing_fig_db  # type: ignore[misc]

        test_app.dependency_overrides[get_db_session] = _override_missing_fig
        r404_fig = await async_client.get(
            f"/api/v1/documents/{doc_id}/figures/FIG-9-9/image",
            headers=headers,
        )
        assert r404_fig.status_code == 404

        # Happy path -> 200 image/jpeg with private cache header
        ok_db = _FakeDb(doc_found=True, fig=sample_fig)

        async def _override_ok() -> AsyncIterator[AsyncSession]:
            yield ok_db  # type: ignore[misc]

        test_app.dependency_overrides[get_db_session] = _override_ok
        r200 = await async_client.get(
            f"/api/v1/documents/{doc_id}/figures/FIG-1-1/image",
            headers=headers,
        )
        assert r200.status_code == 200
        assert r200.headers["content-type"] == "image/jpeg"
        assert r200.headers["cache-control"] == "private, max-age=3600"
        assert "img-src 'self' data: blob:;" in r200.headers["content-security-policy"]
        assert r200.content == b"\xff\xd8\xff\xe0demo-jpeg"
    finally:
        test_app.dependency_overrides.clear()


async def test_upload_document_persists_extracted_figures_and_passes_to_profiler(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
    monkeypatch: Any,
) -> None:
    """Upload saves extracted DocumentFigure rows and exposes figure_count on summary/features."""
    added_objects: list[Any] = []
    seen_profiler_kwargs: dict[str, Any] = {}

    class _UploadDb:
        async def scalar(self, _stmt: Any) -> int:
            return 0

        async def scalars(self, _stmt: Any) -> list[Any]:
            return []

        def add(self, obj: Any) -> None:
            if isinstance(obj, Document):
                obj.id = uuid4()
                obj.created_at = datetime.now(tz=UTC)
            added_objects.append(obj)

        def add_all(self, objs: list[Any]) -> None:
            added_objects.extend(objs)

        async def flush(self) -> None:
            return None

        async def commit(self) -> None:
            return None

    class _FakeParser:
        def __init__(self, **_kwargs: Any) -> None:
            return None

        async def parse(self, **_kwargs: Any) -> ParseResult:
            return ParseResult(
                filename="wiring.pdf",
                content_type="application/pdf",
                byte_size=128,
                sha256="e" * 64,
                raw_text="See Figure 1 for wiring.",
                page_map=[],
                page_count=2,
                figures=[
                    FigureDraft(
                        figure_id="FIG-1-1",
                        page_number=1,
                        source_type="vector",
                        image_sha256="f" * 64,
                        media_type="image/jpeg",
                        image_bytes=b"\xff\xd8\xff\xe0fig",
                        width=220,
                        height=160,
                        nearby_caption="Figure 1: Power rail schematic",
                    )
                ],
                figure_count=1,
            )

    class _FakeProfiler:
        async def start_profile(self, **kwargs: Any) -> Any:
            seen_profiler_kwargs.update(kwargs)
            features = DocumentFeatures(
                char_count=24,
                word_count=5,
                token_count=6,
                page_count=2,
                paragraph_count=1,
                avg_paragraph_tokens=6.0,
                header_count=0,
                header_density_per_1k_tokens=0.0,
                max_header_depth=0,
                code_block_count=0,
                code_ratio=0.0,
                table_line_count=0,
                table_ratio=0.0,
                list_item_count=0,
                detected_format="pdf",
                figure_count=kwargs["figure_count"],
                figure_samples=kwargs["figure_samples"],
            )
            rec = ProfilerRecommendation(
                recommended_config=RecursiveConfig(include_figures=True),
                reasoning="Detected captioned diagram.",
                confidence=0.8,
                used_fallback=False,
            )
            return "thread-fig-1", features, rec

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield _UploadDb()  # type: ignore[misc]

    monkeypatch.setattr("chunk_me.api.v1.documents.DocumentParser", _FakeParser)
    test_app.dependency_overrides[get_db_session] = _override_db
    test_app.dependency_overrides[get_profiler_agent] = lambda: _FakeProfiler()
    try:
        token, _ = create_access_token(test_settings, role="admin", session_id="sess-upload-fig")
        resp = await async_client.post(
            "/api/v1/documents/upload",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": ("wiring.pdf", b"%PDF-1.4 fake", "application/pdf")},
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["document"]["figure_count"] == 1
        assert body["features"]["figure_count"] == 1
        assert body["features"]["figure_samples"] == ["Figure 1: Power rail schematic"]
        assert body["recommendation"]["recommended_config"]["include_figures"] is True
        assert seen_profiler_kwargs["figure_count"] == 1
        assert seen_profiler_kwargs["figure_samples"] == ["Figure 1: Power rail schematic"]
        fig_rows = [obj for obj in added_objects if isinstance(obj, DocumentFigure)]
        assert len(fig_rows) == 1
        assert fig_rows[0].figure_id == "FIG-1-1"
    finally:
        test_app.dependency_overrides.clear()
