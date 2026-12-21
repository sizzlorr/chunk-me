"""PostgreSQL + pgvector integration tests for schema, indexes, and IndexingService."""

import os
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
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
from chunk_me.db.models import Chunk, Document, DocumentIndex
from chunk_me.schemas.chunking import ParentChildConfig, RecursiveConfig
from chunk_me.schemas.documents import PageSpan
from chunk_me.services.embeddings import EmbeddingTaskType
from chunk_me.services.indexing import IndexingService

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


class _Deterministic768Provider:
    """Offline 768-dim embedding provider for database integration tests."""

    def __init__(self, *, fail_once: bool = False) -> None:
        self.call_count = 0
        self._fail_once = fail_once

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
        self.call_count += 1
        if self._fail_once and self.call_count == 1:
            raise RuntimeError("Simulated embedding outage")
        vectors: list[list[float]] = []
        for idx, item in enumerate(texts):
            vec = [0.0] * 768
            vec[0] = float((len(item) % 97) + 1) / 100.0
            vec[1] = float((idx % 53) + 1) / 100.0
            vectors.append(vec)
        return vectors

    async def embed_query(self, query: str) -> list[float]:
        return (await self.embed_texts([query], task_type="RETRIEVAL_QUERY"))[0]


@pytest.fixture
async def pg_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Provide an AsyncSession factory connected to a migrated Postgres+pgvector database."""
    raw_url = _resolve_integration_db_url()
    clean_url, connect_args = prepare_asyncpg_engine_args(raw_url)
    engine: AsyncEngine = create_async_engine(clean_url, connect_args=connect_args)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


async def test_pgvector_extension_and_partial_hnsw_gin_indexes(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify pgvector extension, partial HNSW index, and tsvector GIN index exist."""
    async with pg_session_factory() as session:
        ext = await session.scalar(
            text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
        )
        assert ext == "vector"

        indexes_result = await session.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE tablename = 'chunks' "
                "AND indexname IN ('ix_chunks_embedding_hnsw', 'ix_chunks_tsv_gin')"
            )
        )
        index_defs = {row[0]: row[1] for row in indexes_result.all()}

    assert "ix_chunks_embedding_hnsw" in index_defs
    assert "USING hnsw" in index_defs["ix_chunks_embedding_hnsw"]
    assert "WHERE (embedding IS NOT NULL)" in index_defs["ix_chunks_embedding_hnsw"]
    assert "ix_chunks_tsv_gin" in index_defs
    assert "USING gin" in index_defs["ix_chunks_tsv_gin"]


async def test_indexing_service_recursive_idempotency_and_parent_child(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """End-to-end persistence for recursive (idempotent) and parent_child strategies."""
    doc_id = uuid4()
    page1 = " ".join(f"alpha{i}" for i in range(60))
    page2 = " ".join(f"beta{i}" for i in range(60))
    raw_text = f"{page1}\n\n{page2}"
    page_map = [
        PageSpan(page_number=1, start_char=0, end_char=len(page1)).model_dump(mode="json"),
        PageSpan(page_number=2, start_char=len(page1) + 2, end_char=len(raw_text)).model_dump(
            mode="json"
        ),
    ]

    async with pg_session_factory() as session:
        doc = Document(
            id=doc_id,
            session_id="integration-test",
            is_demo=False,
            filename="integration.md",
            content_type="text/markdown",
            byte_size=len(raw_text.encode("utf-8")),
            sha256="a" * 64,
            raw_text=raw_text,
            page_map=page_map,
        )
        session.add(doc)
        await session.commit()

    try:
        provider = _Deterministic768Provider()
        service = IndexingService(pg_session_factory, provider, batch_size=2)

        rec_cfg = RecursiveConfig(chunk_size=45, chunk_overlap=8)
        idx1 = await service.index_document(document_id=doc_id, config=rec_cfg)
        assert idx1.status == "ready"
        assert idx1.total_chunks >= 3
        assert idx1.embedded_chunks == idx1.total_chunks
        calls_after_first = provider.call_count

        # Idempotent second call must return the existing ready index without re-embedding.
        idx2 = await service.index_document(document_id=doc_id, config=rec_cfg)
        assert idx2.id == idx1.id
        assert provider.call_count == calls_after_first

        pc_cfg = ParentChildConfig(parent_chunk_size=100, child_chunk_size=40, child_overlap=8)
        pc_idx = await service.index_document(document_id=doc_id, config=pc_cfg)
        assert pc_idx.status == "ready"

        async with pg_session_factory() as session:
            chunks = list(
                await session.scalars(
                    select(Chunk)
                    .where(Chunk.index_id == pc_idx.id)
                    .order_by(Chunk.chunk_index.asc())
                )
            )
            tsv_non_null = await session.scalar(
                text("SELECT COUNT(*) FROM chunks WHERE index_id = :idx_id AND tsv IS NOT NULL"),
                {"idx_id": pc_idx.id},
            )

        parents = [c for c in chunks if c.chunk_level == "parent"]
        children = [c for c in chunks if c.chunk_level == "child"]
        assert len(parents) >= 2
        assert len(children) > len(parents)
        assert all(p.embedding is None for p in parents)
        parent_ids = {p.id for p in parents}
        assert all(c.parent_chunk_id in parent_ids for c in children)
        assert all(c.embedding is not None and len(c.embedding) == 768 for c in children)
        assert tsv_non_null == len(chunks)
    finally:
        async with pg_session_factory() as session:
            row = await session.get(Document, doc_id)
            if row is not None:
                await session.delete(row)
                await session.commit()


async def test_indexing_service_failed_index_can_be_retried(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """A failed DocumentIndex resets cleanly and succeeds on subsequent retry."""
    doc_id = uuid4()
    raw_text = " ".join(f"retry{i}" for i in range(40))

    async with pg_session_factory() as session:
        session.add(
            Document(
                id=doc_id,
                session_id="integration-retry",
                is_demo=False,
                filename="retry.txt",
                content_type="text/plain",
                byte_size=len(raw_text),
                sha256="b" * 64,
                raw_text=raw_text,
                page_map=[],
            )
        )
        await session.commit()

    try:
        flaky_provider = _Deterministic768Provider(fail_once=True)
        service = IndexingService(pg_session_factory, flaky_provider, batch_size=16)
        cfg = RecursiveConfig(chunk_size=32, chunk_overlap=4)

        with pytest.raises(RuntimeError, match="Simulated embedding outage"):
            await service.index_document(document_id=doc_id, config=cfg)

        async with pg_session_factory() as session:
            failed_row = await session.scalar(
                select(DocumentIndex).where(DocumentIndex.document_id == doc_id)
            )
            assert failed_row is not None
            assert failed_row.status == "failed"
            assert failed_row.error_message is not None

        recovered = await service.index_document(document_id=doc_id, config=cfg)
        assert recovered.status == "ready"
        assert recovered.error_message is None
        assert recovered.embedded_chunks == recovered.total_chunks > 0
    finally:
        async with pg_session_factory() as session:
            row = await session.get(Document, doc_id)
            if row is not None:
                await session.delete(row)
                await session.commit()


async def test_indexing_service_m14_cleaned_text_dot_leaders_and_kv_tables(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Persist cleaned vs raw text and verify opt-in dot-leader & KV table indexing."""
    doc_id = uuid4()
    raw_text = (
        "ACME Header\n\n"
        "Health care . . . . . 45.2\n\n"
        "**Pin Map**\n"
        "| Pin | Function |\n"
        "| :--- | :--- |\n"
        "| GP0 | UART0_TX |\n"
        "| GP1 | UART0_RX |"
    )
    cleaned_text = (
        "Health care . . . . . 45.2\n\n"
        "**Pin Map**\n"
        "| Pin | Function |\n"
        "| :--- | :--- |\n"
        "| GP0 | UART0_TX |\n"
        "| GP1 | UART0_RX |"
    )
    raw_pm = [PageSpan(page_number=1, start_char=0, end_char=len(raw_text)).model_dump(mode="json")]
    clean_pm = [
        PageSpan(page_number=1, start_char=0, end_char=len(cleaned_text)).model_dump(mode="json")
    ]

    async with pg_session_factory() as session:
        session.add(
            Document(
                id=doc_id,
                session_id="integration-m14",
                is_demo=False,
                filename="m14.pdf",
                content_type="application/pdf",
                byte_size=len(raw_text),
                sha256="c" * 64,
                raw_text=raw_text,
                cleaned_raw_text=cleaned_text,
                page_map=raw_pm,
                cleaned_page_map=clean_pm,
            )
        )
        await session.commit()

    try:
        provider = _Deterministic768Provider()
        service = IndexingService(pg_session_factory, provider, batch_size=16)

        baseline_idx = await service.index_document(
            document_id=doc_id,
            config=RecursiveConfig(chunk_size=256, chunk_overlap=32),
        )
        m14_idx = await service.index_document(
            document_id=doc_id,
            config=RecursiveConfig(
                chunk_size=256,
                chunk_overlap=32,
                strip_headers_footers=True,
                normalize_dot_leaders=True,
                table_format="key_value",
            ),
        )
        assert baseline_idx.id != m14_idx.id

        async with pg_session_factory() as session:
            base_chunks = list(
                await session.scalars(
                    select(Chunk)
                    .where(Chunk.index_id == baseline_idx.id)
                    .order_by(Chunk.chunk_index.asc())
                )
            )
            m14_chunks = list(
                await session.scalars(
                    select(Chunk)
                    .where(Chunk.index_id == m14_idx.id)
                    .order_by(Chunk.chunk_index.asc())
                )
            )

        base_joined = "\n".join(c.content for c in base_chunks)
        m14_joined = "\n".join(c.content for c in m14_chunks)
        assert "ACME Header" in base_joined
        assert "ACME Header" not in m14_joined
        assert "Health care | 45.2" in m14_joined
        assert "Table: Pin Map" in m14_joined
        assert "- Pin: GP0 | Function: UART0_TX" in m14_joined
        assert any("raw_table_markdown" in c.metadata_json for c in m14_chunks)

        # Verify strip_headers_footers=True normalizes to False when cleaned_raw_text is None
        raw_only_doc_id = uuid4()
        async with pg_session_factory() as session:
            session.add(
                Document(
                    id=raw_only_doc_id,
                    session_id="integration-m14-raw-only",
                    is_demo=False,
                    filename="raw-only.md",
                    content_type="text/markdown",
                    byte_size=32,
                    sha256="d" * 64,
                    raw_text="# Title\n\nSimple markdown body.",
                    cleaned_raw_text=None,
                    page_map=[],
                    cleaned_page_map=None,
                )
            )
            await session.commit()

        try:
            async with pg_session_factory() as session:
                clean_req_idx, _ = await service.get_or_create_index(
                    session,
                    document_id=raw_only_doc_id,
                    config=RecursiveConfig(strip_headers_footers=True),
                )
                baseline_raw_idx, _ = await service.get_or_create_index(
                    session,
                    document_id=raw_only_doc_id,
                    config=RecursiveConfig(strip_headers_footers=False),
                )
                assert clean_req_idx.id == baseline_raw_idx.id
                assert clean_req_idx.config["strip_headers_footers"] is False
                await session.commit()
        finally:
            async with pg_session_factory() as session:
                raw_doc = await session.get(Document, raw_only_doc_id)
                if raw_doc is not None:
                    await session.delete(raw_doc)
                    await session.commit()
    finally:
        async with pg_session_factory() as session:
            row = await session.get(Document, doc_id)
            if row is not None:
                await session.delete(row)
                await session.commit()


async def test_indexing_service_m15_figure_chunks_retrieval_metadata_and_cascade(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """include_figures=True captions & indexes figures, retrieves metadata_json, and cascades."""
    from chunk_me.db.models import DocumentFigure
    from chunk_me.services.llm.base import VisionResult
    from chunk_me.services.retrieval import HybridRetrievalService
    from chunk_me.services.vision_captioner import VisionCaptioner

    doc_id = uuid4()
    fig_db_id = uuid4()

    class _StubVision:
        def __init__(self) -> None:
            self.calls = 0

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
            self.calls += 1
            return VisionResult(
                text="Pin GP0 connects directly to UART0_TX transceiver.",
                model=model or "gemini-3.5-flash-lite",
                input_tokens=150,
                output_tokens=20,
            )

    vision_stub = _StubVision()
    captioner = VisionCaptioner(providers={"gemini": vision_stub})
    embedder = _Deterministic768Provider()
    service = IndexingService(
        pg_session_factory,
        embedder,
        vision_captioner=captioner,
        batch_size=8,
    )

    async with pg_session_factory() as session:
        session.add(
            Document(
                id=doc_id,
                session_id="integration-m15-fig",
                is_demo=False,
                filename="wiring-manual.pdf",
                content_type="application/pdf",
                byte_size=128,
                sha256="1" * 64,
                raw_text="See Figure 1 for UART wiring schematic.",
                page_map=[{"page_number": 1, "start_char": 0, "end_char": 39}],
                features={"figure_count": 1},
            )
        )
        await session.flush()
        session.add(
            DocumentFigure(
                id=fig_db_id,
                document_id=doc_id,
                figure_id="FIG-1-1",
                page_number=1,
                source_type="vector",
                image_sha256="2" * 64,
                media_type="image/jpeg",
                image_bytes=b"\xff\xd8\xff\xe0fake-jpeg",
                width=240,
                height=180,
                nearby_caption="Figure 1: UART wiring schematic",
            )
        )
        await session.commit()

    try:
        base_idx = await service.index_document(
            document_id=doc_id,
            config=RecursiveConfig(chunk_size=256, chunk_overlap=32, include_figures=False),
        )
        fig_idx = await service.index_document(
            document_id=doc_id,
            config=RecursiveConfig(chunk_size=256, chunk_overlap=32, include_figures=True),
        )
        assert base_idx.id != fig_idx.id
        assert vision_stub.calls == 1

        async with pg_session_factory() as session:
            persisted_fig = await session.get(DocumentFigure, fig_db_id)
            assert persisted_fig is not None
            assert persisted_fig.vision_description is not None
            assert "UART0_TX" in persisted_fig.vision_description

            retrieval = HybridRetrievalService(embedding_provider=embedder)
            res = await retrieval.retrieve(
                session,
                document_id=doc_id,
                index_id=fig_idx.id,
                query="UART0_TX transceiver wiring",
                top_k=5,
                use_reranker=False,
                session_id="integration-m15-fig",
            )
            fig_hits = [c for c in res.chunks if c.metadata_json.get("is_figure") is True]
            assert len(fig_hits) == 1
            assert fig_hits[0].metadata_json["figure_id"] == "FIG-1-1"
            assert fig_hits[0].metadata_json["vision_described"] is True

        # Re-indexing another strategy with include_figures=True reuses DB caption ($0 LLM)
        second_fig_idx = await service.index_document(
            document_id=doc_id,
            config=RecursiveConfig(chunk_size=128, chunk_overlap=16, include_figures=True),
        )
        assert second_fig_idx.status == "ready"
        assert vision_stub.calls == 1

        # Deleting the document cascades document_figures
        async with pg_session_factory() as session:
            doc_row = await session.get(Document, doc_id)
            assert doc_row is not None
            await session.delete(doc_row)
            await session.commit()

        async with pg_session_factory() as session:
            assert await session.get(DocumentFigure, fig_db_id) is None
    finally:
        async with pg_session_factory() as session:
            doc_row = await session.get(Document, doc_id)
            if doc_row is not None:
                await session.delete(doc_row)
                await session.commit()


async def test_indexing_service_m15_clamps_zero_figures_and_handles_partial_vision_failure(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """include_figures clamps to False when 0 figures exist; partial Vision errors finish ready."""
    from chunk_me.db.models import DocumentFigure
    from chunk_me.services.llm.base import LLMProviderError, VisionResult
    from chunk_me.services.vision_captioner import VisionCaptioner

    no_fig_doc_id = uuid4()
    partial_doc_id = uuid4()
    fig1_id = uuid4()
    fig2_id = uuid4()

    class _PartialVision:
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
            _ = (media_type, prompt, system_prompt, temperature, max_tokens, timeout_seconds)
            if image_bytes == b"fig-2-fail":
                raise LLMProviderError("429 RESOURCE_EXHAUSTED")
            return VisionResult(
                text="Clock tree oscillator feeds PLL block.",
                model=model or "gemini-3.5-flash-lite",
                input_tokens=100,
                output_tokens=15,
            )

    embedder = _Deterministic768Provider()
    service = IndexingService(
        pg_session_factory,
        embedder,
        vision_captioner=VisionCaptioner(providers={"gemini": _PartialVision()}),
        batch_size=8,
    )

    async with pg_session_factory() as session:
        session.add(
            Document(
                id=no_fig_doc_id,
                session_id="integration-m15-clamp",
                is_demo=False,
                filename="text-only.md",
                content_type="text/markdown",
                byte_size=32,
                sha256="3" * 64,
                raw_text="# Plain doc\n\nNo diagrams here.",
                page_map=[],
            )
        )
        session.add(
            Document(
                id=partial_doc_id,
                session_id="integration-m15-partial",
                is_demo=False,
                filename="partial.pdf",
                content_type="application/pdf",
                byte_size=64,
                sha256="4" * 64,
                raw_text="Manual covering clock tree and bus matrix.",
                page_map=[{"page_number": 1, "start_char": 0, "end_char": 42}],
                features={"figure_count": 2},
            )
        )
        await session.flush()
        session.add_all(
            [
                DocumentFigure(
                    id=fig1_id,
                    document_id=partial_doc_id,
                    figure_id="FIG-1-1",
                    page_number=1,
                    source_type="vector",
                    image_sha256="5" * 64,
                    media_type="image/jpeg",
                    image_bytes=b"fig-1-ok",
                    width=200,
                    height=150,
                    nearby_caption="Figure 1: Clock tree",
                ),
                DocumentFigure(
                    id=fig2_id,
                    document_id=partial_doc_id,
                    figure_id="FIG-1-2",
                    page_number=1,
                    source_type="vector",
                    image_sha256="6" * 64,
                    media_type="image/jpeg",
                    image_bytes=b"fig-2-fail",
                    width=200,
                    height=150,
                    nearby_caption="Figure 2: Bus matrix",
                ),
            ]
        )
        await session.commit()

    try:
        async with pg_session_factory() as session:
            clamped_idx, _ = await service.get_or_create_index(
                session,
                document_id=no_fig_doc_id,
                config=RecursiveConfig(include_figures=True),
            )
            base_idx, _ = await service.get_or_create_index(
                session,
                document_id=no_fig_doc_id,
                config=RecursiveConfig(include_figures=False),
            )
            assert clamped_idx.id == base_idx.id
            assert clamped_idx.config["include_figures"] is False
            await session.commit()

        partial_idx = await service.index_document(
            document_id=partial_doc_id,
            config=RecursiveConfig(chunk_size=256, chunk_overlap=32, include_figures=True),
        )
        assert partial_idx.status == "ready"

        async with pg_session_factory() as session:
            db_fig1 = await session.get(DocumentFigure, fig1_id)
            db_fig2 = await session.get(DocumentFigure, fig2_id)
            assert db_fig1 is not None and db_fig1.vision_description is not None
            assert db_fig2 is not None and db_fig2.vision_description is None
            chunks = list(
                await session.scalars(select(Chunk).where(Chunk.index_id == partial_idx.id))
            )
            fig_chunks = {
                c.metadata_json["figure_id"]: c
                for c in chunks
                if c.metadata_json.get("is_figure") is True
            }
            assert fig_chunks["FIG-1-1"].metadata_json["vision_described"] is True
            assert fig_chunks["FIG-1-2"].metadata_json["vision_described"] is False
            assert "Figure 2: Bus matrix" in fig_chunks["FIG-1-2"].content
    finally:
        async with pg_session_factory() as session:
            for target_id in (no_fig_doc_id, partial_doc_id):
                row = await session.get(Document, target_id)
                if row is not None:
                    await session.delete(row)
            await session.commit()
