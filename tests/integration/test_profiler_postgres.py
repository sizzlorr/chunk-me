"""Integration tests for LangGraph AsyncPostgresSaver HITL checkpointing on Postgres."""

import asyncio
import os
from collections.abc import Sequence
from pathlib import Path
from uuid import uuid4

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from chunk_me.agents.profiler import ProfilerAgent
from chunk_me.core.database import create_session_factory, prepare_asyncpg_engine_args
from chunk_me.db.models import Chunk, Document, DocumentIndex
from chunk_me.schemas.chunking import RecursiveConfig
from chunk_me.services.embeddings import EmbeddingTaskType
from chunk_me.services.indexing import IndexingService
from chunk_me.services.llm.base import LLMResult

_DEFAULT_LOCAL_DB_URL = "postgresql+asyncpg://chunkme:chunkme@localhost:5432/chunkme"


def _resolve_asyncpg_url() -> str:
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


def _to_psycopg_url(asyncpg_url: str) -> str:
    return make_url(asyncpg_url).set(drivername="postgresql").render_as_string(hide_password=False)


class _MockProfilerLLM:
    async def generate_structured[T: BaseModel](
        self,
        *,
        prompt: str,
        system_prompt: str,
        response_model: type[T],
        model: str | None = None,
        temperature: float = 0.0,
    ) -> LLMResult[T]:
        _ = (prompt, system_prompt, model, temperature)
        parsed = response_model.model_validate(
            {
                "strategy": "recursive",
                "reasoning": "Clean structured recommendation for Postgres checkpoint test.",
                "confidence": 0.88,
                "chunk_size": 256,
                "chunk_overlap": 32,
            }
        )
        return LLMResult(parsed=parsed, raw_text="{}", model="gemini-3.5-flash-lite")


class _Deterministic768Provider:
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
        vectors: list[list[float]] = []
        for idx, item in enumerate(texts):
            vec = [0.0] * 768
            vec[0] = float((len(item) % 89) + 1) / 100.0
            vec[1] = float((idx % 37) + 1) / 100.0
            vectors.append(vec)
        return vectors

    async def embed_query(self, query: str) -> list[float]:
        return (await self.embed_texts([query], task_type="RETRIEVAL_QUERY"))[0]


async def test_profiler_hitl_persists_checkpoint_across_agent_instances() -> None:
    """AsyncPostgresSaver persists interrupt state and resumes into live indexing."""
    asyncpg_url = _resolve_asyncpg_url()
    psycopg_url = _to_psycopg_url(asyncpg_url)
    clean_url, connect_args = prepare_asyncpg_engine_args(asyncpg_url)

    engine: AsyncEngine = create_async_engine(clean_url, connect_args=connect_args)
    session_factory = create_session_factory(engine)
    checkpoint_pool: AsyncConnectionPool[AsyncConnection[DictRow]] = AsyncConnectionPool(
        conninfo=psycopg_url,
        connection_class=AsyncConnection[DictRow],
        min_size=1,
        max_size=3,
        open=False,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
    )

    doc_id = uuid4()
    thread_id = f"test-profiler-{uuid4().hex}"
    raw_text = " ".join(f"checkpoint_word_{i}" for i in range(60))

    await checkpoint_pool.open()
    try:
        checkpointer = AsyncPostgresSaver(checkpoint_pool)
        await checkpointer.setup()

        async with session_factory() as session:
            session.add(
                Document(
                    id=doc_id,
                    session_id="profiler-pg-test",
                    is_demo=False,
                    filename="checkpoint.txt",
                    content_type="text/plain",
                    byte_size=len(raw_text),
                    sha256="f" * 64,
                    raw_text=raw_text,
                    page_map=[],
                )
            )
            await session.commit()

        indexing_service = IndexingService(
            session_factory,
            _Deterministic768Provider(),
            batch_size=16,
        )
        agent_1 = ProfilerAgent(
            session_factory=session_factory,
            indexing_service=indexing_service,
            llm_provider=_MockProfilerLLM(),
            checkpointer=checkpointer,
        )

        returned_thread_id, features, rec = await agent_1.start_profile(
            document_id=doc_id,
            filename="checkpoint.txt",
            content_type="text/plain",
            page_count=1,
            raw_text=raw_text,
            thread_id=thread_id,
        )
        assert returned_thread_id == thread_id
        assert features.word_count == 60
        assert rec.used_fallback is False

        # Construct a fresh ProfilerAgent instance sharing only the Postgres checkpointer.
        agent_2 = ProfilerAgent(
            session_factory=session_factory,
            indexing_service=indexing_service,
            llm_provider=_MockProfilerLLM(),
            checkpointer=checkpointer,
        )
        approved_cfg = RecursiveConfig(chunk_size=40, chunk_overlap=8)
        index_id = await agent_2.approve_and_enqueue(
            thread_id=thread_id,
            approved_config=approved_cfg,
        )

        # Wait for the tracked background task to finish indexing into Postgres.
        if indexing_service._active_tasks:
            await asyncio.gather(*list(indexing_service._active_tasks))

        async with session_factory() as session:
            index_row = await session.get(DocumentIndex, index_id)
            assert index_row is not None
            assert index_row.status == "ready"
            assert index_row.embedded_chunks == index_row.total_chunks > 0
            chunk_count = len(
                list(await session.scalars(select(Chunk).where(Chunk.index_id == index_id)))
            )
            assert chunk_count == index_row.total_chunks
    finally:
        async with session_factory() as session:
            row = await session.get(Document, doc_id)
            if row is not None:
                await session.delete(row)
                await session.commit()
            for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                await session.execute(
                    text(f"DELETE FROM {table} WHERE thread_id = :tid"),
                    {"tid": thread_id},
                )
            await session.commit()
        await checkpoint_pool.close()
        await engine.dispose()
