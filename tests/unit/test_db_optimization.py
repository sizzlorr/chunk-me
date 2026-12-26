"""Unit tests for M24 PostgreSQL query, index, snapshot, and checkpoint optimizations."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chunk_me.agents.profiler import ProfilerAgent
from chunk_me.core.cleanup import delete_checkpoint_threads, purge_orphaned_checkpoints
from chunk_me.db.models import Document, DocumentIndex
from chunk_me.schemas.chunking import ChunkingConfig
from chunk_me.schemas.documents import DocumentSummary
from chunk_me.schemas.retrieval import RetrievalTelemetry, RetrieveResponse
from chunk_me.services.arena.tracing import retrieval_trace_output, snapshot_payload
from chunk_me.services.llm.base import LLMResult
from chunk_me.services.retrieval.sql import _DENSE_ONLY_SQL, _HYBRID_RRF_SQL, _SPARSE_ONLY_SQL
from tests.unit.arena_fixtures import sample_chunk


def test_document_has_cleaned_text_loaded_and_deferred_fallback() -> None:
    """has_cleaned_text uses loaded cleaned_raw_text first, then falls back to generated flag."""
    loaded_cleaned = Document(
        id=uuid4(),
        filename="a.pdf",
        content_type="application/pdf",
        byte_size=10,
        sha256="a" * 64,
        raw_text="raw",
        cleaned_raw_text="cleaned",
        page_map=[],
    )
    assert loaded_cleaned.has_cleaned_text is True

    loaded_empty = Document(
        id=uuid4(),
        filename="b.pdf",
        content_type="application/pdf",
        byte_size=10,
        sha256="b" * 64,
        raw_text="raw",
        cleaned_raw_text=None,
        page_map=[],
    )
    assert loaded_empty.has_cleaned_text is False

    # Simulate SQLAlchemy deferring cleaned_raw_text while populating has_cleaned_text_flag.
    deferred_true = Document(
        id=uuid4(),
        filename="c.pdf",
        content_type="application/pdf",
        byte_size=10,
        sha256="c" * 64,
        page_map=[],
        has_cleaned_text_flag=True,
    )
    assert deferred_true.has_cleaned_text is True

    deferred_false = Document(
        id=uuid4(),
        filename="d.pdf",
        content_type="application/pdf",
        byte_size=10,
        sha256="d" * 64,
        page_map=[],
        has_cleaned_text_flag=False,
    )
    assert deferred_false.has_cleaned_text is False


def test_snapshot_payload_and_trace_output_strip_raw_table_markdown() -> None:
    """Snapshots strip raw_table_markdown without mutating chunks or dropping other metadata."""
    chunk = sample_chunk(0, "KV table chunk").model_copy(
        update={
            "metadata_json": {
                "start_char": 0,
                "end_char": 20,
                "table_caption": "Table A-1",
                "raw_table_markdown": "| col |\n|---|\n| val |",
                "is_figure": False,
            }
        }
    )
    near_miss = sample_chunk(1, "Near-miss table chunk").model_copy(
        update={
            "raw_rank": 2,
            "final_rank": 2,
            "metadata_json": {
                "table_caption": "Table A-2",
                "raw_table_markdown": "| x |\n|---|\n| y |",
            },
        }
    )
    response = RetrieveResponse(
        document_id=uuid4(),
        index_id=uuid4(),
        query="table values",
        chunks=[chunk],
        near_miss_chunks=[near_miss],
        telemetry=RetrievalTelemetry(
            embed_ms=1.0,
            db_search_ms=2.0,
            rerank_ms=0.0,
            total_ms=3.0,
            dense_candidates=1,
            sparse_candidates=1,
            fused_candidates=2,
            hydrated_candidates=2,
            reranker_enabled=False,
            strategy="recursive",
        ),
    )

    snap = snapshot_payload(response)
    snap_chunks = cast(list[dict[str, Any]], snap["chunks"])
    snap_misses = cast(list[dict[str, Any]], snap["near_miss_chunks"])
    assert "raw_table_markdown" not in snap_chunks[0]["metadata_json"]
    assert snap_chunks[0]["metadata_json"]["table_caption"] == "Table A-1"
    assert "raw_table_markdown" not in snap_misses[0]["metadata_json"]
    assert snap_misses[0]["metadata_json"]["table_caption"] == "Table A-2"

    traced = retrieval_trace_output(response)
    traced_chunks = cast(list[dict[str, Any]], traced["chunks"])
    traced_misses = cast(list[dict[str, Any]], traced["near_miss_chunks"])
    assert "raw_table_markdown" not in traced_chunks[0]["metadata_json"]
    assert "raw_table_markdown" not in traced_misses[0]["metadata_json"]

    # Source RetrievedChunk objects remain untouched.
    assert "raw_table_markdown" in chunk.metadata_json
    assert "raw_table_markdown" in near_miss.metadata_json


def test_retrieval_sql_is_hnsw_eligible_and_deduplicates_tsquery() -> None:
    """Dense ORDER BY omits ', id ASC' for HNSW; sparse CTEs compute tsquery once per leg."""
    for sql in (_DENSE_ONLY_SQL, _HYBRID_RRF_SQL):
        assert "ORDER BY embedding <=> CAST(:query_vec AS vector)\n" in sql
        assert "ROW_NUMBER()" not in sql.split("dense_candidates AS", maxsplit=1)[0]

    for sql in (_SPARSE_ONLY_SQL, _HYBRID_RRF_SQL):
        assert sql.count("websearch_to_tsquery('english', :query_text)") == 1
        assert sql.count("websearch_to_tsquery('english', :relaxed_query_text)") == 1
        assert sql.count("ts_rank_cd(") == 2


async def test_profiler_agent_omits_raw_text_from_checkpoint_state() -> None:
    """start_profile computes features before ainvoke so raw_text is not stored in checkpoints."""

    class _StubLLM:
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
                    "reasoning": "Test recommendation.",
                    "confidence": 0.85,
                }
            )
            return LLMResult(parsed=parsed, raw_text="{}", model="gemini-3.5-flash-lite")

    class _StubIndexer:
        async def get_or_create_index(
            self,
            _session: Any,
            *,
            document_id: UUID,
            config: ChunkingConfig,
            name: str | None = None,
        ) -> tuple[DocumentIndex, bool]:
            _ = (document_id, config, name)
            raise AssertionError("Should not enqueue during start_profile")

    @asynccontextmanager
    async def _noop_session() -> Any:
        yield None

    checkpointer = MemorySaver()
    agent = ProfilerAgent(
        session_factory=cast(async_sessionmaker[AsyncSession], _noop_session),
        indexing_service=cast(Any, _StubIndexer()),
        llm_provider=_StubLLM(),
        checkpointer=checkpointer,
    )

    secret_body = "VERY_LONG_DOCUMENT_BODY_MUST_NOT_BE_CHECKPOINTED " * 20
    thread_id, features, rec = await agent.start_profile(
        document_id=uuid4(),
        filename="secret.txt",
        content_type="text/plain",
        page_count=1,
        raw_text=secret_body,
    )
    assert features.word_count == 20
    assert rec.used_fallback is False

    snapshot = await agent._graph.aget_state(config={"configurable": {"thread_id": thread_id}})
    assert "raw_text" not in snapshot.values
    assert "features" in snapshot.values
    assert "recommendation" in snapshot.values


class _FakeExecResult:
    def __init__(self, rowcount: int) -> None:
        self.rowcount = rowcount


class _FakeCheckpointSession:
    def __init__(self, *, has_table: bool, rowcount: int = 3) -> None:
        self._has_table = has_table
        self._rowcount = rowcount
        self.executed: list[tuple[str, dict[str, Any] | None]] = []
        self.committed = False

    async def __aenter__(self) -> "_FakeCheckpointSession":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def scalar(self, _stmt: Any) -> Any:
        return "checkpoints" if self._has_table else None

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _FakeExecResult:
        self.executed.append((str(stmt), params))
        return _FakeExecResult(self._rowcount)

    async def commit(self) -> None:
        self.committed = True


async def test_checkpoint_cleanup_helpers_guard_missing_table_and_delete_all_three() -> None:
    """Cleanup helpers no-op without checkpoints table and clear writes/blobs/checkpoints."""
    missing_session = _FakeCheckpointSession(has_table=False)
    missing_factory = cast(async_sessionmaker[AsyncSession], lambda: missing_session)
    assert await delete_checkpoint_threads(missing_factory, ["tid-1"]) == 0
    assert missing_session.executed == []
    assert await purge_orphaned_checkpoints(missing_factory) == 0
    assert missing_session.executed == []

    present_session = _FakeCheckpointSession(has_table=True, rowcount=4)
    present_factory = cast(async_sessionmaker[AsyncSession], lambda: present_session)
    assert await delete_checkpoint_threads(present_factory, ["tid-1", "tid-1", ""]) == 4
    assert [sql.split()[2] for sql, _ in present_session.executed] == [
        "checkpoint_writes",
        "checkpoint_blobs",
        "checkpoints",
    ]
    assert present_session.executed[0][1] == {"tids": ["tid-1"]}
    assert present_session.committed is True

    orphan_session = _FakeCheckpointSession(has_table=True, rowcount=2)
    orphan_factory = cast(async_sessionmaker[AsyncSession], lambda: orphan_session)
    assert await purge_orphaned_checkpoints(orphan_factory) == 2
    assert [sql.split()[2] for sql, _ in orphan_session.executed] == [
        "checkpoint_writes",
        "checkpoint_blobs",
        "checkpoints",
    ]
    assert orphan_session.committed is True

    # Ensure DocumentSummary validates cleanly against ORM Document with deferred flag.
    summary = DocumentSummary.model_validate(
        Document(
            id=uuid4(),
            filename="summary.pdf",
            content_type="application/pdf",
            byte_size=42,
            sha256="e" * 64,
            is_demo=False,
            page_map=[],
            has_cleaned_text_flag=True,
            created_at=datetime.now(tz=UTC),
            indexes=[],
        )
    )
    assert summary.has_cleaned_text is True
