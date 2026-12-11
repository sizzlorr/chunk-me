"""Background TTL cleanup worker for expired anonymous session uploads."""

import asyncio
import contextlib
from datetime import UTC, datetime

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chunk_me.core.logging import get_logger
from chunk_me.db.models import Document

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


class SessionCleanupWorker:
    """Periodic asyncio background task purging expired session-scoped documents."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        interval_seconds: int = 900,
    ) -> None:
        self._session_factory = session_factory
        self._interval_seconds = max(1, interval_seconds)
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
            except Exception as exc:
                _LOGGER.warning("session_cleanup_failed", error=str(exc))
