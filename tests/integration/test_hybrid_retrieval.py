"""PostgreSQL + pgvector integration tests for RRF SQL, hydration, and FlashRank."""

import os
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from chunk_me.core.database import create_session_factory, prepare_asyncpg_engine_args
from chunk_me.db.models import Chunk, Document, DocumentIndex
from chunk_me.services.embeddings import EmbeddingTaskType
from chunk_me.services.reranker import FlashRankReranker
from chunk_me.services.retrieval import (
    HybridRetrievalService,
    IndexNotFoundError,
    IndexNotReadyError,
)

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


def _basis_vector(dim0: float, dim1: float, dim2: float = 0.0) -> list[float]:
    vec = [0.0] * 768
    vec[0] = dim0
    vec[1] = dim1
    vec[2] = dim2
    return vec


class _QueryBasisEmbeddingProvider:
    """Deterministic 768-dim provider returning the unit axis [1, 0, 0, ...] for queries."""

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
        return [_basis_vector(1.0, 0.0) for _ in texts]

    async def embed_query(self, query: str) -> list[float]:
        _ = query
        return _basis_vector(1.0, 0.0)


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


async def test_hybrid_rrf_combines_dense_sparse_and_boosts_both(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify dense-only, sparse-only, and RRF boost when both dense & FTS match."""
    doc_id = uuid4()
    index_id = uuid4()

    async with pg_session_factory() as session:
        session.add(
            Document(
                id=doc_id,
                session_id="hybrid-test-session",
                is_demo=False,
                filename="hybrid.md",
                content_type="text/markdown",
                byte_size=256,
                sha256="c" * 64,
                raw_text="hybrid test document",
                page_map=[],
            )
        )
        session.add(
            DocumentIndex(
                id=index_id,
                document_id=doc_id,
                config_hash="h" * 64,
                strategy="recursive",
                config={"strategy": "recursive", "chunk_size": 512, "chunk_overlap": 64},
                status="ready",
                total_chunks=4,
                embedded_chunks=4,
            )
        )
        await session.flush()

        # Dense-only chunk: closest vector, no keyword match.
        dense_only = Chunk(
            id=uuid4(),
            index_id=index_id,
            document_id=doc_id,
            chunk_level="standard",
            chunk_index=0,
            content="Semantic concept without the exact lexical token.",
            token_count=8,
            page_number=1,
            metadata_json={},
            embedding=_basis_vector(0.99, 0.14),
        )
        # Hybrid chunk: matches BOTH top-k vector similarity AND FTS exact keyword.
        hybrid_both = Chunk(
            id=uuid4(),
            index_id=index_id,
            document_id=doc_id,
            chunk_level="standard",
            chunk_index=1,
            content="This section defines xylophone_rrf and explains xylophone_rrf fusion.",
            token_count=9,
            page_number=1,
            metadata_json={},
            embedding=_basis_vector(0.95, 0.31),
        )
        # Filler chunk so candidate_k=3 excludes sparse_only from dense_candidates.
        filler = Chunk(
            id=uuid4(),
            index_id=index_id,
            document_id=doc_id,
            chunk_level="standard",
            chunk_index=2,
            content="Background paragraph without target keyword.",
            token_count=6,
            page_number=2,
            metadata_json={},
            embedding=_basis_vector(0.70, 0.71),
        )
        # Sparse-only chunk: orthogonal vector (outside dense top-3), matches FTS keyword.
        sparse_only = Chunk(
            id=uuid4(),
            index_id=index_id,
            document_id=doc_id,
            chunk_level="standard",
            chunk_index=3,
            content="Mention of xylophone_rrf in an unrelated appendix.",
            token_count=8,
            page_number=2,
            metadata_json={},
            embedding=_basis_vector(0.0, 1.0),
        )
        session.add_all([dense_only, hybrid_both, filler, sparse_only])
        await session.commit()

    try:
        service = HybridRetrievalService(
            embedding_provider=_QueryBasisEmbeddingProvider(),
            reranker=None,
            candidate_multiplier=1,
            min_candidates=3,
        )
        async with pg_session_factory() as session:
            response = await service.retrieve(
                session,
                document_id=doc_id,
                index_id=index_id,
                query="xylophone_rrf",
                top_k=3,
                use_reranker=False,
                rrf_k=60,
                session_id="hybrid-test-session",
            )

        assert response.telemetry.dense_candidates == 3
        assert response.telemetry.sparse_candidates == 2
        assert response.telemetry.fused_candidates == 4
        assert response.telemetry.reranker_enabled is False
        assert response.telemetry.strategy == "recursive"

        by_id = {c.chunk_id: c for c in response.chunks}
        # Hybrid chunk matches both dense and sparse, so its RRF score beats single-signal chunks.
        top = response.chunks[0]
        assert top.chunk_id == hybrid_both.id
        assert top.dense_score is not None
        assert top.sparse_score is not None
        assert top.rrf_score > response.chunks[1].rrf_score
        assert dense_only.id in by_id and by_id[dense_only.id].sparse_score is None
        assert sparse_only.id in by_id and by_id[sparse_only.id].dense_score is None
    finally:
        async with pg_session_factory() as session:
            row = await session.get(Document, doc_id)
            if row is not None:
                await session.delete(row)
                await session.commit()


async def test_parent_child_hydration_and_flashrank_rerank_on_postgres(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verify parent deduplication, matched_excerpt retention, and FlashRank rank shifting."""
    doc_id = uuid4()
    index_id = uuid4()

    parent1_id = uuid4()
    parent2_id = uuid4()

    async with pg_session_factory() as session:
        session.add(
            Document(
                id=doc_id,
                session_id=None,
                is_demo=True,
                filename="parent_child_demo.md",
                content_type="text/markdown",
                byte_size=512,
                sha256="d" * 64,
                raw_text="demo parent child doc",
                page_map=[],
            )
        )
        session.add(
            DocumentIndex(
                id=index_id,
                document_id=doc_id,
                config_hash="p" * 64,
                strategy="parent_child",
                config={
                    "strategy": "parent_child",
                    "parent_chunk_size": 1200,
                    "child_chunk_size": 256,
                    "child_overlap": 32,
                },
                status="ready",
                total_chunks=3,
                embedded_chunks=3,
            )
        )
        await session.flush()

        p1 = Chunk(
            id=parent1_id,
            index_id=index_id,
            document_id=doc_id,
            chunk_level="parent",
            chunk_index=0,
            content=(
                "Sourdough bread baking relies on natural wild yeast starter, hydration, "
                "gluten folding, and a preheated Dutch oven for an airy crumb."
            ),
            token_count=26,
            page_number=1,
            section_path="Baking",
            metadata_json={},
            embedding=None,
        )
        p2 = Chunk(
            id=parent2_id,
            index_id=index_id,
            document_id=doc_id,
            chunk_level="parent",
            chunk_index=1,
            content=(
                "Reciprocal rank fusion combines dense pgvector cosine similarity with sparse "
                "PostgreSQL full-text search rankings before cross-encoder reranking."
            ),
            token_count=24,
            page_number=2,
            section_path="Hybrid Search",
            metadata_json={},
            embedding=None,
        )
        session.add_all([p1, p2])
        await session.flush()

        # Give P1's children higher RRF rank so FlashRank must promote P2 from raw_rank=2 -> 1.
        p1_c1 = Chunk(
            id=uuid4(),
            index_id=index_id,
            document_id=doc_id,
            parent_chunk_id=parent1_id,
            chunk_level="child",
            chunk_index=2,
            content="Best child excerpt under baking mentioning fusion_anchor.",
            token_count=10,
            page_number=1,
            section_path="Baking",
            metadata_json={},
            embedding=_basis_vector(0.99, 0.05),
        )
        p1_c2 = Chunk(
            id=uuid4(),
            index_id=index_id,
            document_id=doc_id,
            parent_chunk_id=parent1_id,
            chunk_level="child",
            chunk_index=3,
            content="Second child under baking with lower score.",
            token_count=8,
            page_number=1,
            section_path="Baking",
            metadata_json={},
            embedding=_basis_vector(0.50, 0.86),
        )
        p2_c1 = Chunk(
            id=uuid4(),
            index_id=index_id,
            document_id=doc_id,
            parent_chunk_id=parent2_id,
            chunk_level="child",
            chunk_index=4,
            content="Child excerpt covering pgvector RRF fusion.",
            token_count=8,
            page_number=2,
            section_path="Hybrid Search",
            metadata_json={},
            embedding=_basis_vector(0.90, 0.43),
        )
        session.add_all([p1_c1, p1_c2, p2_c1])
        await session.commit()

    try:
        reranker = FlashRankReranker(
            model_name="ms-marco-MiniLM-L-12-v2",
            cache_dir=".cache/flashrank",
        )
        service = HybridRetrievalService(
            embedding_provider=_QueryBasisEmbeddingProvider(),
            reranker=reranker,
            min_candidates=10,
        )
        async with pg_session_factory() as session:
            response = await service.retrieve(
                session,
                document_id=doc_id,
                index_id=index_id,
                query="How does reciprocal rank fusion combine pgvector and full-text search?",
                top_k=5,
                use_reranker=True,
                session_id="any-visitor-session",
            )

        assert response.telemetry.reranker_enabled is True
        assert response.telemetry.hydrated_candidates == 2
        assert len(response.chunks) == 2

        winner, runner_up = response.chunks
        assert winner.chunk_id == parent2_id
        assert winner.chunk_level == "parent"
        assert winner.raw_rank == 2
        assert winner.final_rank == 1
        assert winner.rerank_score is not None
        assert runner_up.rerank_score is not None
        assert winner.rerank_score > runner_up.rerank_score
        assert winner.matched_excerpt == "Child excerpt covering pgvector RRF fusion."

        assert runner_up.chunk_id == parent1_id
        assert (
            runner_up.matched_excerpt == "Best child excerpt under baking mentioning fusion_anchor."
        )
        assert runner_up.raw_rank == 1
        assert runner_up.final_rank == 2
    finally:
        async with pg_session_factory() as session:
            row = await session.get(Document, doc_id)
            if row is not None:
                await session.delete(row)
                await session.commit()


async def test_retrieval_enforces_session_isolation_and_ready_status(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Private docs reject other sessions and pending indexes raise IndexNotReadyError."""
    doc_id = uuid4()
    pending_idx_id = uuid4()

    async with pg_session_factory() as session:
        session.add(
            Document(
                id=doc_id,
                session_id="owner-session",
                is_demo=False,
                filename="private.txt",
                content_type="text/plain",
                byte_size=64,
                sha256="e" * 64,
                raw_text="private content",
                page_map=[],
            )
        )
        session.add(
            DocumentIndex(
                id=pending_idx_id,
                document_id=doc_id,
                config_hash="x" * 64,
                strategy="recursive",
                config={"strategy": "recursive", "chunk_size": 512, "chunk_overlap": 64},
                status="pending",
                total_chunks=0,
                embedded_chunks=0,
            )
        )
        await session.commit()

    try:
        service = HybridRetrievalService(embedding_provider=_QueryBasisEmbeddingProvider())
        async with pg_session_factory() as session:
            with pytest.raises(IndexNotFoundError):
                await service.retrieve(
                    session,
                    document_id=doc_id,
                    index_id=pending_idx_id,
                    query="private",
                    session_id="intruder-session",
                )

            with pytest.raises(IndexNotReadyError):
                await service.retrieve(
                    session,
                    document_id=doc_id,
                    index_id=pending_idx_id,
                    query="private",
                    session_id="owner-session",
                )
    finally:
        async with pg_session_factory() as session:
            row = await session.get(Document, doc_id)
            if row is not None:
                await session.delete(row)
                await session.commit()


async def test_hybrid_rrf_uses_relaxed_or_sparse_fallback_on_verbose_query(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Verbose natural-language queries with extra unmatched words fall back to OR sparse FTS."""
    doc_id = uuid4()
    index_id = uuid4()

    async with pg_session_factory() as session:
        session.add(
            Document(
                id=doc_id,
                session_id="relaxed-or-session",
                is_demo=False,
                filename="relaxed_fts.md",
                content_type="text/markdown",
                byte_size=256,
                sha256="f" * 64,
                raw_text="relaxed fts fallback test",
                page_map=[],
            )
        )
        session.add(
            DocumentIndex(
                id=index_id,
                document_id=doc_id,
                config_hash="z" * 64,
                strategy="recursive",
                config={"strategy": "recursive", "chunk_size": 512, "chunk_overlap": 64},
                status="ready",
                total_chunks=1,
                embedded_chunks=1,
            )
        )
        await session.flush()

        chunk = Chunk(
            id=uuid4(),
            index_id=index_id,
            document_id=doc_id,
            chunk_level="standard",
            chunk_index=0,
            content="Reciprocal rank fusion combines pgvector cosine similarity with GIN FTS.",
            token_count=12,
            page_number=1,
            metadata_json={},
            embedding=_basis_vector(0.0, 1.0),
        )
        session.add(chunk)
        await session.commit()

    try:
        service = HybridRetrievalService(
            embedding_provider=_QueryBasisEmbeddingProvider(),
            reranker=None,
            candidate_multiplier=1,
            min_candidates=5,
        )
        async with pg_session_factory() as session:
            response = await service.retrieve(
                session,
                document_id=doc_id,
                index_id=index_id,
                query="How does pgvector cosine similarity work alongside nonexistenttokenxyz?",
                top_k=5,
                use_reranker=False,
                session_id="relaxed-or-session",
            )

        assert response.telemetry.sparse_candidates == 1
        assert len(response.chunks) == 1
        assert response.chunks[0].sparse_score is not None
        assert response.chunks[0].sparse_score > 0.0

        async with pg_session_factory() as session:
            strict_only_response = await service.retrieve(
                session,
                document_id=doc_id,
                index_id=index_id,
                query="How does pgvector cosine similarity work alongside nonexistenttokenxyz?",
                top_k=5,
                use_reranker=False,
                retrieval_mode="sparse_only",
                fts_mode="strict_only",
                session_id="relaxed-or-session",
            )
        assert strict_only_response.telemetry.sparse_candidates == 0
        assert strict_only_response.chunks == []
    finally:
        async with pg_session_factory() as session:
            row = await session.get(Document, doc_id)
            if row is not None:
                await session.delete(row)
                await session.commit()
