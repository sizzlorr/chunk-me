"""Integration tests for LangGraph AsyncPostgresSaver HITL checkpointing on Postgres."""

import asyncio
from uuid import UUID, uuid4

import pytest
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.integration.conftest import Deterministic768Provider

from chunk_me.agents.profiler import ProfilerAgent
from chunk_me.db.models import Chunk, Document, DocumentIndex
from chunk_me.schemas.chunking import RecursiveConfig
from chunk_me.services.indexing import IndexingService
from chunk_me.services.llm.base import LLMResult

pytestmark = pytest.mark.asyncio(loop_scope="session")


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


async def test_profiler_hitl_persists_checkpoint_across_agent_instances(
    pg_session_factory: async_sessionmaker[AsyncSession],
    checkpoint_pool: AsyncConnectionPool[AsyncConnection[DictRow]],
    track_document_cleanup: list[UUID],
) -> None:
    """AsyncPostgresSaver persists interrupt state and resumes into live indexing."""
    doc_id = uuid4()
    track_document_cleanup.append(doc_id)
    thread_id = f"test-profiler-{uuid4().hex}"
    raw_text = " ".join(f"checkpoint_word_{i}" for i in range(60))
    checkpointer = AsyncPostgresSaver(checkpoint_pool)

    try:
        async with pg_session_factory() as session:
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
            pg_session_factory,
            Deterministic768Provider(),
            batch_size=16,
        )
        agent_1 = ProfilerAgent(
            session_factory=pg_session_factory,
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
            session_factory=pg_session_factory,
            indexing_service=indexing_service,
            llm_provider=_MockProfilerLLM(),
            checkpointer=checkpointer,
        )
        index_id = await agent_2.approve_and_enqueue(
            thread_id=thread_id,
            approved_config=RecursiveConfig(chunk_size=40, chunk_overlap=8),
        )

        if indexing_service._active_tasks:
            await asyncio.gather(*list(indexing_service._active_tasks))

        async with pg_session_factory() as session:
            index_row = await session.get(DocumentIndex, index_id)
            assert index_row is not None
            assert index_row.status == "ready"
            assert index_row.embedded_chunks == index_row.total_chunks > 0
            chunk_count = len(
                list(await session.scalars(select(Chunk).where(Chunk.index_id == index_id)))
            )
            assert chunk_count == index_row.total_chunks
    finally:
        async with pg_session_factory() as session:
            for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                await session.execute(
                    text(f"DELETE FROM {table} WHERE thread_id = :tid"),
                    {"tid": thread_id},
                )
            await session.commit()
