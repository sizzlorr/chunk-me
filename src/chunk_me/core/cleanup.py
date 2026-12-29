"""Background TTL cleanup worker for expired anonymous session uploads."""

import asyncio
import contextlib
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chunk_me.core.logging import get_logger
from chunk_me.core.security import ADMIN_SESSION_ID
from chunk_me.db.models import ArenaRun, BenchmarkReport, ConfigPreset, Document, DocumentIndex

_LOGGER = get_logger(__name__)


async def purge_expired_session_documents(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    now: datetime | None = None,
) -> int:
    """Delete expired non-demo session documents (cascading indexes, chunks, and runs)."""
    cutoff = now or datetime.now(tz=UTC)
    stmt = (
        delete(Document)
        .where(
            Document.is_demo.is_(False),
            Document.expires_at.is_not(None),
            Document.expires_at < cutoff,
        )
        .returning(Document.id)
    )
    async with session_factory() as session:
        deleted_ids = list((await session.scalars(stmt)).all())
        await session.commit()

    deleted_count = len(deleted_ids)
    if deleted_count > 0:
        _LOGGER.info("session_cleanup_completed", deleted_count=deleted_count)
    else:
        _LOGGER.debug("session_cleanup_completed", deleted_count=0)
    return deleted_count


async def recover_stale_indexes(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    older_than_seconds: int = 900,
    now: datetime | None = None,
) -> int:
    """Mark orphaned or timed-out ``DocumentIndex`` jobs as ``failed`` so users can retry."""
    current = now or datetime.now(tz=UTC)
    if older_than_seconds <= 0:
        stmt = (
            update(DocumentIndex)
            .where(DocumentIndex.status == "running")
            .values(
                status="failed",
                error_message=(
                    "Indexing was interrupted by a server restart. Click Retry to re-index."
                ),
            )
            .returning(DocumentIndex.id)
        )
    else:
        stale_before = current - timedelta(seconds=older_than_seconds)
        stmt = (
            update(DocumentIndex)
            .where(
                DocumentIndex.status.in_(("pending", "running")),
                DocumentIndex.created_at < stale_before,
            )
            .values(
                status="failed",
                error_message="Indexing timed out before completion. Click Retry to re-index.",
            )
            .returning(DocumentIndex.id)
        )

    async with session_factory() as session:
        recovered_ids = list((await session.scalars(stmt)).all())
        await session.commit()

    recovered_count = len(recovered_ids)
    if recovered_count > 0:
        _LOGGER.warning("stale_indexes_recovered", recovered_count=recovered_count)
    return recovered_count


async def purge_expired_demo_arena_runs(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    ttl_hours: int = 24,
    now: datetime | None = None,
) -> int:
    """Delete expired non-admin Arena runs executed against persistent ``is_demo=True`` docs."""
    cutoff = (now or datetime.now(tz=UTC)) - timedelta(hours=max(1, ttl_hours))
    demo_doc_ids = select(Document.id).where(Document.is_demo.is_(True))
    stmt = (
        delete(ArenaRun)
        .where(
            ArenaRun.session_id.is_not(None),
            ArenaRun.session_id != ADMIN_SESSION_ID,
            ArenaRun.created_at < cutoff,
            ArenaRun.document_id.in_(demo_doc_ids),
        )
        .returning(ArenaRun.id)
    )
    async with session_factory() as session:
        deleted_ids = list((await session.scalars(stmt)).all())
        await session.commit()

    deleted_count = len(deleted_ids)
    if deleted_count > 0:
        _LOGGER.info("demo_arena_runs_cleanup_completed", deleted_count=deleted_count)
    else:
        _LOGGER.debug("demo_arena_runs_cleanup_completed", deleted_count=0)
    return deleted_count


async def purge_expired_private_reports(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    ttl_days: int = 30,
    now: datetime | None = None,
) -> int:
    """Delete expired non-admin private benchmark reports while keeping public & admin reports."""
    cutoff = (now or datetime.now(tz=UTC)) - timedelta(days=max(1, ttl_days))
    stmt = (
        delete(BenchmarkReport)
        .where(
            BenchmarkReport.is_public.is_(False),
            BenchmarkReport.session_id.is_not(None),
            BenchmarkReport.session_id != ADMIN_SESSION_ID,
            BenchmarkReport.created_at < cutoff,
        )
        .returning(BenchmarkReport.id)
    )
    async with session_factory() as session:
        deleted_ids = list((await session.scalars(stmt)).all())
        await session.commit()

    deleted_count = len(deleted_ids)
    if deleted_count > 0:
        _LOGGER.info("private_reports_cleanup_completed", deleted_count=deleted_count)
    else:
        _LOGGER.debug("private_reports_cleanup_completed", deleted_count=0)
    return deleted_count


async def purge_expired_private_presets(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    ttl_days: int = 30,
    now: datetime | None = None,
) -> int:
    """Delete expired non-admin private config presets while keeping public & admin presets."""
    cutoff = (now or datetime.now(tz=UTC)) - timedelta(days=max(1, ttl_days))
    stmt = (
        delete(ConfigPreset)
        .where(
            ConfigPreset.is_public.is_(False),
            ConfigPreset.session_id.is_not(None),
            ConfigPreset.session_id != ADMIN_SESSION_ID,
            ConfigPreset.created_at < cutoff,
        )
        .returning(ConfigPreset.id)
    )
    async with session_factory() as session:
        deleted_ids = list((await session.scalars(stmt)).all())
        await session.commit()

    deleted_count = len(deleted_ids)
    if deleted_count > 0:
        _LOGGER.info("private_presets_cleanup_completed", deleted_count=deleted_count)
    else:
        _LOGGER.debug("private_presets_cleanup_completed", deleted_count=0)
    return deleted_count


async def delete_checkpoint_threads(
    session_factory: async_sessionmaker[AsyncSession],
    thread_ids: Sequence[str],
) -> int:
    """Delete LangGraph checkpoint rows for the given ``thread_ids`` if tables exist."""
    cleaned_ids = list(dict.fromkeys(tid for tid in thread_ids if tid))
    if not cleaned_ids:
        return 0

    async with session_factory() as session:
        has_table = bool(await session.scalar(text("SELECT to_regclass('public.checkpoints')")))
        if not has_table:
            return 0
        await session.execute(
            text("DELETE FROM checkpoint_writes WHERE thread_id = ANY(:tids)"),
            {"tids": cleaned_ids},
        )
        await session.execute(
            text("DELETE FROM checkpoint_blobs WHERE thread_id = ANY(:tids)"),
            {"tids": cleaned_ids},
        )
        res = await session.execute(
            text("DELETE FROM checkpoints WHERE thread_id = ANY(:tids)"),
            {"tids": cleaned_ids},
        )
        await session.commit()
    return max(0, int(getattr(res, "rowcount", 0) or 0))


async def purge_orphaned_checkpoints(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    min_age_seconds: int = 900,
    now: datetime | None = None,
) -> int:
    """Delete stale LangGraph checkpoint rows not referenced by any ``profiler_thread_id``.

    Enforces a ``min_age_seconds`` grace window so in-flight uploads executing
    ``ProfilerAgent.start_profile`` on the separate autocommit ``psycopg`` pool
    before committing ``documents.profiler_thread_id`` are never pruned.
    """
    cutoff = (now or datetime.now(tz=UTC)) - timedelta(seconds=max(0, min_age_seconds))
    async with session_factory() as session:
        has_table = bool(await session.scalar(text("SELECT to_regclass('public.checkpoints')")))
        if not has_table:
            return 0
        stale_stmt = text(
            "SELECT c.thread_id "
            "FROM checkpoints c "
            "WHERE NOT EXISTS ("
            "    SELECT 1 FROM documents d WHERE d.profiler_thread_id = c.thread_id"
            ") "
            "GROUP BY c.thread_id "
            "HAVING MAX("
            "    CASE "
            "        WHEN c.checkpoint ? 'ts' AND NULLIF(c.checkpoint->>'ts', '') IS NOT NULL "
            "        THEN (c.checkpoint->>'ts')::timestamptz "
            "        ELSE '-infinity'::timestamptz "
            "    END"
            ") < :cutoff"
        )
        stale_tids = list((await session.scalars(stale_stmt, {"cutoff": cutoff})).all())
        if not stale_tids:
            _LOGGER.debug("orphaned_checkpoints_cleanup_completed", deleted_count=0)
            return 0
        await session.execute(
            text("DELETE FROM checkpoint_writes WHERE thread_id = ANY(:tids)"),
            {"tids": stale_tids},
        )
        await session.execute(
            text("DELETE FROM checkpoint_blobs WHERE thread_id = ANY(:tids)"),
            {"tids": stale_tids},
        )
        res = await session.execute(
            text("DELETE FROM checkpoints WHERE thread_id = ANY(:tids)"),
            {"tids": stale_tids},
        )
        await session.commit()

    deleted_count = max(0, int(getattr(res, "rowcount", 0) or 0))
    if deleted_count > 0:
        _LOGGER.info("orphaned_checkpoints_cleanup_completed", deleted_count=deleted_count)
    else:
        _LOGGER.debug("orphaned_checkpoints_cleanup_completed", deleted_count=0)
    return deleted_count


class SessionCleanupWorker:
    """Periodic asyncio background task purging expired session-scoped documents."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        interval_seconds: int = 21600,
        stale_index_timeout_seconds: int = 0,
        demo_run_ttl_hours: int = 0,
        private_report_ttl_days: int = 0,
        purge_checkpoints: bool = False,
    ) -> None:
        self._session_factory = session_factory
        self._interval_seconds = max(1, interval_seconds)
        self._stale_index_timeout_seconds = max(0, stale_index_timeout_seconds)
        self._demo_run_ttl_hours = max(0, demo_run_ttl_hours)
        self._private_report_ttl_days = max(0, private_report_ttl_days)
        self._purge_checkpoints = purge_checkpoints
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        """Spawn the background cleanup loop if it is not already running."""
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run_loop(), name="session-cleanup-worker")

    async def stop(self) -> None:
        """Cancel and await the background cleanup task cleanly."""
        if self._task is None:
            return
        if not self._task.done():
            self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    async def run_once(self, *, now: datetime | None = None) -> int:
        """Execute a single cleanup sweep immediately."""
        return await purge_expired_session_documents(self._session_factory, now=now)

    async def _run_loop(self) -> None:
        while True:
            await asyncio.sleep(self._interval_seconds)
            try:
                await self.run_once()
                if self._stale_index_timeout_seconds > 0:
                    await recover_stale_indexes(
                        self._session_factory,
                        older_than_seconds=self._stale_index_timeout_seconds,
                    )
                if self._demo_run_ttl_hours > 0:
                    await purge_expired_demo_arena_runs(
                        self._session_factory,
                        ttl_hours=self._demo_run_ttl_hours,
                    )
                if self._private_report_ttl_days > 0:
                    await purge_expired_private_reports(
                        self._session_factory,
                        ttl_days=self._private_report_ttl_days,
                    )
                    await purge_expired_private_presets(
                        self._session_factory,
                        ttl_days=self._private_report_ttl_days,
                    )
                if self._purge_checkpoints:
                    await purge_orphaned_checkpoints(self._session_factory)
            except Exception as exc:
                _LOGGER.warning("session_cleanup_failed", error=str(exc))
