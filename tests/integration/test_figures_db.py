"""PostgreSQL integration tests for figure isolation queries and isolated caption persistence."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.integration.conftest import Deterministic768Provider, StubVisionProvider

from chunk_me.db.figures import load_accessible_figure
from chunk_me.db.models import Chunk, Document, DocumentFigure
from chunk_me.schemas.chunking import RecursiveConfig
from chunk_me.services.indexing import IndexingService
from chunk_me.services.vision_captioner import VisionCaptioner

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_load_accessible_figure_enforces_session_and_demo_isolation(
    pg_session_factory: async_sessionmaker[AsyncSession],
    track_document_cleanup: list[UUID],
) -> None:
    """load_accessible_figure returns owned/demo rows and rejects cross-session or missing IDs."""
    owned_doc_id = uuid4()
    demo_doc_id = uuid4()
    track_document_cleanup.extend([owned_doc_id, demo_doc_id])

    async with pg_session_factory() as session:
        session.add_all(
            [
                Document(
                    id=owned_doc_id,
                    session_id="fig-owner-sess",
                    is_demo=False,
                    filename="private.pdf",
                    content_type="application/pdf",
                    byte_size=64,
                    sha256="7" * 64,
                    raw_text="Private figure doc.",
                    page_map=[],
                ),
                Document(
                    id=demo_doc_id,
                    session_id=None,
                    is_demo=True,
                    filename="demo-fig-test.pdf",
                    content_type="application/pdf",
                    byte_size=64,
                    sha256="8" * 64,
                    raw_text="Demo figure doc.",
                    page_map=[],
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                DocumentFigure(
                    id=uuid4(),
                    document_id=owned_doc_id,
                    figure_id="FIG-1-1",
                    page_number=1,
                    source_type="vector",
                    image_sha256="9" * 64,
                    media_type="image/jpeg",
                    image_bytes=b"\xff\xd8\xff\xe0owner",
                    width=200,
                    height=150,
                    nearby_caption="Owner diagram",
                ),
                DocumentFigure(
                    id=uuid4(),
                    document_id=demo_doc_id,
                    figure_id="FIG-1-1",
                    page_number=1,
                    source_type="raster",
                    image_sha256="a" * 64,
                    media_type="image/jpeg",
                    image_bytes=b"\xff\xd8\xff\xe0demo",
                    width=220,
                    height=160,
                    nearby_caption="Demo diagram",
                ),
            ]
        )
        await session.commit()

    async with pg_session_factory() as session:
        owner_hit = await load_accessible_figure(
            session,
            document_id=owned_doc_id,
            figure_id="FIG-1-1",
            session_id="fig-owner-sess",
        )
        assert owner_hit is not None
        assert owner_hit.image_bytes == b"\xff\xd8\xff\xe0owner"

        assert (
            await load_accessible_figure(
                session,
                document_id=owned_doc_id,
                figure_id="FIG-1-1",
                session_id="other-sess",
            )
            is None
        )

        demo_hit = await load_accessible_figure(
            session,
            document_id=demo_doc_id,
            figure_id="FIG-1-1",
            session_id="other-sess",
        )
        assert demo_hit is not None
        assert demo_hit.image_bytes == b"\xff\xd8\xff\xe0demo"

        assert (
            await load_accessible_figure(
                session,
                document_id=owned_doc_id,
                figure_id="FIG-9-9",
                session_id="fig-owner-sess",
            )
            is None
        )


async def test_indexing_survives_isolated_caption_persist_failure_without_missing_greenlet(
    pg_session_factory: async_sessionmaker[AsyncSession],
    track_document_cleanup: list[UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Caption persist DB errors do not expire outer session ORM objects or fail indexing."""
    doc_id = uuid4()
    track_document_cleanup.append(doc_id)

    vision_stub = StubVisionProvider(text="Isolated snapshot survived DB persist failure.")
    service = IndexingService(
        pg_session_factory,
        Deterministic768Provider(fixed_vector=[0.01] * 768),
        vision_captioner=VisionCaptioner(providers={"gemini": vision_stub}),
        batch_size=8,
    )

    async def _fail_persist(_desc: str, _model: str, *, figure_db_id: Any) -> None:
        _ = figure_db_id
        raise RuntimeError("simulated caption db outage")

    monkeypatch.setattr(service, "_persist_figure_caption", _fail_persist)

    async with pg_session_factory() as session:
        session.add(
            Document(
                id=doc_id,
                session_id="fig-persist-fail",
                is_demo=False,
                filename="persist-fail.pdf",
                content_type="application/pdf",
                byte_size=64,
                sha256="b" * 64,
                raw_text="Diagram overview text.",
                page_map=[{"page_number": 1, "start_char": 0, "end_char": 22}],
                features={"figure_count": 1},
            )
        )
        await session.flush()
        session.add(
            DocumentFigure(
                id=uuid4(),
                document_id=doc_id,
                figure_id="FIG-1-1",
                page_number=1,
                source_type="vector",
                image_sha256="c" * 64,
                media_type="image/jpeg",
                image_bytes=b"\xff\xd8\xff\xe0img",
                width=200,
                height=150,
                nearby_caption="Figure 1: Resilient schematic",
            )
        )
        await session.commit()

    idx = await service.index_document(
        document_id=doc_id,
        config=RecursiveConfig(chunk_size=256, chunk_overlap=32, include_figures=True),
    )
    assert idx.status == "ready"
    async with pg_session_factory() as session:
        chunks = list(await session.scalars(select(Chunk).where(Chunk.index_id == idx.id)))
        fig_chunks = [c for c in chunks if c.metadata_json.get("is_figure") is True]
        assert len(fig_chunks) == 1
        assert "Isolated snapshot survived DB persist failure." in fig_chunks[0].content
        assert fig_chunks[0].metadata_json["vision_described"] is True


async def test_indexing_reuses_vision_caption_across_duplicate_artwork_in_document(
    pg_session_factory: async_sessionmaker[AsyncSession],
    track_document_cleanup: list[UUID],
) -> None:
    """Two DocumentFigure rows sharing image_sha256 produce 2 chunks with 1 Vision LLM call."""
    doc_id = uuid4()
    track_document_cleanup.append(doc_id)

    vision_stub = StubVisionProvider(text="LED resistor wiring diagram.")
    service = IndexingService(
        pg_session_factory,
        Deterministic768Provider(fixed_vector=[0.02] * 768),
        vision_captioner=VisionCaptioner(providers={"gemini": vision_stub}, redis_client=None),
        batch_size=8,
    )
    shared_sha = "d" * 64
    async with pg_session_factory() as session:
        session.add(
            Document(
                id=doc_id,
                session_id="fig-reuse-sess",
                is_demo=False,
                filename="reused-artwork.pdf",
                content_type="application/pdf",
                byte_size=64,
                sha256="e" * 64,
                raw_text="LED chapters text.",
                page_map=[{"page_number": 1, "start_char": 0, "end_char": 18}],
                features={"figure_count": 2},
            )
        )
        await session.flush()
        session.add_all(
            [
                DocumentFigure(
                    id=uuid4(),
                    document_id=doc_id,
                    figure_id="FIG-2-1",
                    page_number=2,
                    source_type="raster",
                    image_sha256=shared_sha,
                    media_type="image/jpeg",
                    image_bytes=b"\xff\xd8\xff\xe0shared",
                    width=220,
                    height=180,
                    nearby_caption="Fig. 3: PWM LED wiring",
                ),
                DocumentFigure(
                    id=uuid4(),
                    document_id=doc_id,
                    figure_id="FIG-4-1",
                    page_number=4,
                    source_type="raster",
                    image_sha256=shared_sha,
                    media_type="image/jpeg",
                    image_bytes=b"\xff\xd8\xff\xe0shared",
                    width=220,
                    height=180,
                    nearby_caption="Fig. 4: Wireless LED wiring",
                ),
            ]
        )
        await session.commit()

    idx = await service.index_document(
        document_id=doc_id,
        config=RecursiveConfig(chunk_size=256, chunk_overlap=32, include_figures=True),
    )
    assert idx.status == "ready"
    assert vision_stub.calls == 1

    async with pg_session_factory() as session:
        chunks = list(await session.scalars(select(Chunk).where(Chunk.index_id == idx.id)))
        fig_chunks = sorted(
            (c for c in chunks if c.metadata_json.get("is_figure") is True),
            key=lambda c: c.page_number or 0,
        )
        assert len(fig_chunks) == 2
        assert "Fig. 3: PWM LED wiring" in fig_chunks[0].content
        assert "Fig. 4: Wireless LED wiring" in fig_chunks[1].content
        assert all("LED resistor wiring diagram." in c.content for c in fig_chunks)

        stored_figs = list(
            await session.scalars(
                select(DocumentFigure)
                .where(DocumentFigure.document_id == doc_id)
                .order_by(DocumentFigure.page_number)
            )
        )
        assert [f.vision_description for f in stored_figs] == [
            "LED resistor wiring diagram.",
            "LED resistor wiring diagram.",
        ]
