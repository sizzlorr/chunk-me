"""PostgreSQL integration tests for figure isolation queries and isolated caption persistence."""

import os
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from chunk_me.core.database import create_session_factory, prepare_asyncpg_engine_args
from chunk_me.db.figures import load_accessible_figure
from chunk_me.db.models import Chunk, Document, DocumentFigure
from chunk_me.schemas.chunking import RecursiveConfig
from chunk_me.services.embeddings import EmbeddingTaskType
from chunk_me.services.indexing import IndexingService
from chunk_me.services.llm.base import VisionResult
from chunk_me.services.vision_captioner import VisionCaptioner

_DEFAULT_LOCAL_DB_URL = "postgresql+asyncpg://chunkme:chunkme@localhost:5432/chunkme"


def _resolve_integration_db_url() -> str:
    env_url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if env_url:
        return env_url
    dotenv_path = Path(".env")
    if dotenv_path.is_file():
        for line in dotenv_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("DATABASE_URL="):
                raw = stripped.split("=", 1)[1].strip().strip('"').strip("'")
                if raw.startswith("postgresql+asyncpg://"):
                    return raw
    return _DEFAULT_LOCAL_DB_URL


class _StubEmbedder:
    @property
    def model_name(self) -> str:
        return "gemini-embedding-001"

    @property
    def dimensions(self) -> int:
        return 768

    async def embed_texts(
        self,
        texts: Sequence[str],
        *,
        task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        _ = task_type
        return [[0.01] * 768 for _ in texts]

    async def embed_query(self, query: str) -> list[float]:
        return (await self.embed_texts([query], task_type="RETRIEVAL_QUERY"))[0]


@pytest.fixture
async def pg_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Provide an AsyncSession factory connected to Postgres+pgvector."""
    clean_url, connect_args = prepare_asyncpg_engine_args(_resolve_integration_db_url())
    engine: AsyncEngine = create_async_engine(clean_url, connect_args=connect_args)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


async def test_load_accessible_figure_enforces_session_and_demo_isolation(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """load_accessible_figure returns owned/demo rows and rejects cross-session or missing IDs."""
    owned_doc_id = uuid4()
    demo_doc_id = uuid4()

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

    try:
        async with pg_session_factory() as session:
            owner_hit = await load_accessible_figure(
                session,
                document_id=owned_doc_id,
                figure_id="FIG-1-1",
                session_id="fig-owner-sess",
            )
            assert owner_hit is not None
            assert owner_hit.image_bytes == b"\xff\xd8\xff\xe0owner"

            cross_session = await load_accessible_figure(
                session,
                document_id=owned_doc_id,
                figure_id="FIG-1-1",
                session_id="other-sess",
            )
            assert cross_session is None

            demo_hit = await load_accessible_figure(
                session,
                document_id=demo_doc_id,
                figure_id="FIG-1-1",
                session_id="other-sess",
            )
            assert demo_hit is not None
            assert demo_hit.image_bytes == b"\xff\xd8\xff\xe0demo"

            missing_fig = await load_accessible_figure(
                session,
                document_id=owned_doc_id,
                figure_id="FIG-9-9",
                session_id="fig-owner-sess",
            )
            assert missing_fig is None
    finally:
        async with pg_session_factory() as session:
            for doc_id in (owned_doc_id, demo_doc_id):
                row = await session.get(Document, doc_id)
                if row is not None:
                    await session.delete(row)
            await session.commit()


async def test_indexing_survives_isolated_caption_persist_failure_without_missing_greenlet(
    pg_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: Any,
) -> None:
    """Caption persist DB errors do not expire outer session ORM objects or fail indexing."""
    doc_id = uuid4()
    fig_id = uuid4()

    class _OkVision:
        async def generate_from_image(
            self,
            *,
            image_bytes: bytes,
            media_type: str,
            prompt: str,
            system_prompt: str,
            model: str | None = None,
            temperature: float = 0.0,
            max_tokens: int = 512,
            timeout_seconds: float | None = None,
        ) -> VisionResult:
            _ = (
                image_bytes,
                media_type,
                prompt,
                system_prompt,
                temperature,
                max_tokens,
                timeout_seconds,
            )
            return VisionResult(
                text="Isolated snapshot survived DB persist failure.",
                model=model or "gemini-3.5-flash-lite",
                input_tokens=100,
                output_tokens=12,
            )

    service = IndexingService(
        pg_session_factory,
        _StubEmbedder(),
        vision_captioner=VisionCaptioner(providers={"gemini": _OkVision()}),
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
                id=fig_id,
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

    try:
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
    finally:
        async with pg_session_factory() as session:
            row = await session.get(Document, doc_id)
            if row is not None:
                await session.delete(row)
                await session.commit()
