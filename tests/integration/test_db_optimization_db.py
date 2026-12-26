"""Live PostgreSQL integration tests for M24 deferred TOAST loading & generated flags."""

import json
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import selectinload

from chunk_me.api.v1.documents import _DEFERRED_DOCUMENT_COLUMNS
from chunk_me.core.cleanup import purge_orphaned_checkpoints
from chunk_me.core.database import create_session_factory, prepare_asyncpg_engine_args
from chunk_me.db.models import Document
from chunk_me.schemas.documents import DocumentSummary
from chunk_me.services.arena.benchmarks import query_arena_benchmarks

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


@pytest.fixture
async def pg_session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Provide an AsyncSession factory connected to a migrated Postgres database."""
    raw_url = _resolve_integration_db_url()
    clean_url, connect_args = prepare_asyncpg_engine_args(raw_url)
    engine: AsyncEngine = create_async_engine(clean_url, connect_args=connect_args)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


async def test_deferred_document_loading_reads_generated_has_cleaned_text(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Deferred Document queries keep TOAST cols unloaded and serialize has_cleaned_text safely."""
    doc_id = uuid4()
    async with pg_session_factory() as session:
        session.add(
            Document(
                id=doc_id,
                session_id="m24-deferred-test",
                is_demo=False,
                filename="deferred.pdf",
                content_type="application/pdf",
                byte_size=128,
                sha256="d" * 64,
                raw_text="Raw PDF text body " * 20,
                cleaned_raw_text="Cleaned markdown",
                page_map=[{"page_number": 1, "start_char": 0, "end_char": 20}],
                cleaned_page_map=[{"page_number": 1, "start_char": 0, "end_char": 16}],
            )
        )
        await session.commit()

    try:
        async with pg_session_factory() as session:
            stmt = (
                select(Document)
                .options(selectinload(Document.indexes), *_DEFERRED_DOCUMENT_COLUMNS)
                .where(Document.id == doc_id)
            )
            loaded = await session.scalar(stmt)
            assert loaded is not None

            unloaded = inspect(loaded).unloaded
            assert "raw_text" in unloaded
            assert "cleaned_raw_text" in unloaded
            assert "page_map" in unloaded
            assert "cleaned_page_map" in unloaded

            assert loaded.has_cleaned_text is True
            summary = DocumentSummary.model_validate(loaded)
            assert summary.has_cleaned_text is True
            assert summary.id == doc_id
            assert summary.indexes == []

            # Updating a deferred Document and committing must keep has_cleaned_text_flag loaded
            # via __mapper_args__ = {"eager_defaults": True} (UPDATE ... RETURNING).
            loaded.custom_instructions = "Use concise bullets."
            await session.commit()
            post_unloaded = inspect(loaded).unloaded
            assert "cleaned_raw_text" in post_unloaded
            assert "has_cleaned_text_flag" not in post_unloaded
            assert loaded.has_cleaned_text is True
            updated_summary = DocumentSummary.model_validate(loaded)
            assert updated_summary.has_cleaned_text is True
            assert updated_summary.custom_instructions == "Use concise bullets."
    finally:
        async with pg_session_factory() as session:
            row = await session.get(Document, doc_id)
            if row is not None:
                await session.delete(row)
                await session.commit()


async def test_query_arena_benchmarks_handles_zero_matching_runs(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Single-pass benchmark SQL returns zeroed overview & empty leaderboards when no runs exist."""
    doc_id = uuid4()
    async with pg_session_factory() as session:
        session.add(
            Document(
                id=doc_id,
                session_id="m24-empty-bench",
                is_demo=False,
                filename="empty_bench.md",
                content_type="text/markdown",
                byte_size=32,
                sha256="e" * 64,
                raw_text="empty bench doc",
                page_map=[],
            )
        )
        await session.commit()

    try:
        async with pg_session_factory() as session:
            res = await query_arena_benchmarks(
                session,
                document_id=doc_id,
                session_id="m24-empty-bench",
                instructions_filter="all",
            )
        assert res.document_id == doc_id
        assert res.total_runs == 0
        assert res.judged_runs == 0
        assert res.baseline_runs == 0
        assert res.prompted_runs == 0
        assert res.total_cost_usd == 0.0
        assert res.models == []
        assert res.strategies == []
    finally:
        async with pg_session_factory() as session:
            row = await session.get(Document, doc_id)
            if row is not None:
                await session.delete(row)
                await session.commit()


async def test_purge_orphaned_checkpoints_preserves_recent_and_deletes_stale(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Orphan cleanup deletes stale threads across all 3 tables while sparing recent ones."""
    async with pg_session_factory() as session:
        has_table = bool(await session.scalar(text("SELECT to_regclass('public.checkpoints')")))
    if not has_table:
        pytest.skip("LangGraph checkpoints table is not initialized in this database.")

    now = datetime.now(tz=UTC)
    stale_ts = (now - timedelta(hours=2)).isoformat()
    recent_ts = now.isoformat()
    stale_tid = f"m24-stale-{uuid4().hex}"
    recent_tid = f"m24-recent-{uuid4().hex}"

    async with pg_session_factory() as session:
        for tid, ts in ((stale_tid, stale_ts), (recent_tid, recent_ts)):
            await session.execute(
                text(
                    "INSERT INTO checkpoints "
                    "(thread_id, checkpoint_ns, checkpoint_id, type, checkpoint, metadata) "
                    "VALUES (:tid, '', 'cp-1', 'json', CAST(:cp AS jsonb), '{}'::jsonb)"
                ),
                {"tid": tid, "cp": json.dumps({"ts": ts})},
            )
            await session.execute(
                text(
                    "INSERT INTO checkpoint_blobs "
                    "(thread_id, checkpoint_ns, channel, version, type, blob) "
                    "VALUES (:tid, '', 'features', '1', 'json', :blob)"
                ),
                {"tid": tid, "blob": b"{}"},
            )
            await session.execute(
                text(
                    "INSERT INTO checkpoint_writes "
                    "(thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel, type, blob) "
                    "VALUES (:tid, '', 'cp-1', 'task-1', 0, 'features', 'json', :blob)"
                ),
                {"tid": tid, "blob": b"{}"},
            )
        await session.commit()

    try:
        deleted = await purge_orphaned_checkpoints(
            pg_session_factory,
            min_age_seconds=900,
            now=now,
        )
        assert deleted >= 1

        async with pg_session_factory() as session:
            for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
                stale_cnt = int(
                    (
                        await session.scalar(
                            text(f"SELECT COUNT(*) FROM {table} WHERE thread_id = :tid"),
                            {"tid": stale_tid},
                        )
                    )
                    or 0
                )
                recent_cnt = int(
                    (
                        await session.scalar(
                            text(f"SELECT COUNT(*) FROM {table} WHERE thread_id = :tid"),
                            {"tid": recent_tid},
                        )
                    )
                    or 0
                )
                assert stale_cnt == 0, f"Expected stale row removed from {table}"
                assert recent_cnt == 1, f"Expected recent row preserved in {table}"
    finally:
        async with pg_session_factory() as session:
            for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                await session.execute(
                    text(f"DELETE FROM {table} WHERE thread_id = ANY(:tids)"),
                    {"tids": [stale_tid, recent_tid]},
                )
            await session.commit()
