"""Live PostgreSQL integration tests for M24 deferred TOAST loading & checkpoint cleanup."""

import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from chunk_me.api.v1.documents import _DEFERRED_DOCUMENT_COLUMNS
from chunk_me.core.cleanup import purge_orphaned_checkpoints
from chunk_me.db.models import Document
from chunk_me.schemas.documents import DocumentSummary

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_deferred_document_loading_reads_generated_has_cleaned_text(
    pg_session_factory: async_sessionmaker[AsyncSession],
    track_document_cleanup: list[UUID],
) -> None:
    """Deferred Document queries keep TOAST cols unloaded and serialize has_cleaned_text safely."""
    doc_id = uuid4()
    track_document_cleanup.append(doc_id)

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


async def test_purge_orphaned_checkpoints_preserves_recent_and_deletes_stale(
    pg_session_factory: async_sessionmaker[AsyncSession],
    ensure_checkpoint_tables: None,
) -> None:
    """Orphan cleanup deletes stale threads across all 3 tables while sparing recent ones."""
    _ = ensure_checkpoint_tables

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
