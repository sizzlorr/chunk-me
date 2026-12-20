"""Unit tests for periodic expired session document TTL cleanup."""

import asyncio
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, cast
from uuid import uuid4

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import chunk_me.core.cleanup as cleanup_module
from chunk_me.core.cleanup import (
    SessionCleanupWorker,
    purge_expired_demo_arena_runs,
    purge_expired_private_presets,
    purge_expired_private_reports,
    purge_expired_session_documents,
    recover_stale_indexes,
)


class _FakeScalarResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return list(self._rows)


class _StubCleanupSession:
    def __init__(self, deleted_ids: list[Any]) -> None:
        self._deleted_ids = deleted_ids
        self.statements: list[Any] = []
        self.committed = False

    async def __aenter__(self) -> "_StubCleanupSession":
        return self

    async def __aexit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _tb: TracebackType | None,
    ) -> None:
        return None

    async def scalars(self, stmt: Any) -> _FakeScalarResult:
        self.statements.append(stmt)
        return _FakeScalarResult(self._deleted_ids)

    async def commit(self) -> None:
        self.committed = True


async def test_purge_expired_session_documents_filters_non_demo_and_commits() -> None:
    deleted_ids = [uuid4(), uuid4()]
    stub_session = _StubCleanupSession(deleted_ids)
    session_factory = cast(async_sessionmaker[AsyncSession], lambda: stub_session)
    cutoff = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)

    deleted_count = await purge_expired_session_documents(session_factory, now=cutoff)

    assert deleted_count == 2
    assert stub_session.committed is True
    assert len(stub_session.statements) == 1

    compiled_sql = str(
        stub_session.statements[0].compile(dialect=cast(Any, postgresql.dialect)()),
    )
    assert "DELETE FROM documents" in compiled_sql
    assert "documents.is_demo IS false" in compiled_sql
    assert "documents.expires_at IS NOT NULL" in compiled_sql
    assert "documents.expires_at <" in compiled_sql


async def test_session_cleanup_worker_survives_errors_and_stops_cleanly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    async def _fake_purge(
        _session_factory: async_sessionmaker[AsyncSession],
        *,
        now: datetime | None = None,
    ) -> int:
        nonlocal calls
        _ = now
        calls += 1
        if calls == 1:
            raise RuntimeError("transient DB error")
        return 1

    orig_sleep = asyncio.sleep

    async def _fast_sleep(_seconds: float) -> None:
        await orig_sleep(0.001)

    monkeypatch.setattr(cleanup_module, "purge_expired_session_documents", _fake_purge)
    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)

    dummy_factory = cast(async_sessionmaker[AsyncSession], lambda: None)
    worker = SessionCleanupWorker(dummy_factory, interval_seconds=1)
    worker.start()

    for _ in range(50):
        if calls >= 3:
            break
        await orig_sleep(0.005)

    await worker.stop()
    assert calls >= 3


async def test_recover_stale_indexes_compiles_startup_and_periodic_updates() -> None:
    startup_session = _StubCleanupSession([uuid4()])
    startup_factory = cast(async_sessionmaker[AsyncSession], lambda: startup_session)

    recovered_startup = await recover_stale_indexes(startup_factory, older_than_seconds=0)
    assert recovered_startup == 1
    assert startup_session.committed is True
    startup_sql = str(
        startup_session.statements[0].compile(dialect=cast(Any, postgresql.dialect)()),
    )
    assert "UPDATE document_indexes" in startup_sql
    assert "document_indexes.status =" in startup_sql

    periodic_session = _StubCleanupSession([uuid4(), uuid4()])
    periodic_factory = cast(async_sessionmaker[AsyncSession], lambda: periodic_session)
    fixed_now = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)

    recovered_periodic = await recover_stale_indexes(
        periodic_factory,
        older_than_seconds=900,
        now=fixed_now,
    )
    assert recovered_periodic == 2
    assert periodic_session.committed is True
    periodic_sql = str(
        periodic_session.statements[0].compile(dialect=cast(Any, postgresql.dialect)()),
    )
    assert "UPDATE document_indexes" in periodic_sql
    assert "document_indexes.status IN" in periodic_sql
    assert "document_indexes.created_at <" in periodic_sql


async def test_purge_expired_demo_arena_runs_and_private_reports_compile_safely() -> None:
    fixed_now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

    runs_session = _StubCleanupSession([uuid4()])
    runs_factory = cast(async_sessionmaker[AsyncSession], lambda: runs_session)
    deleted_runs = await purge_expired_demo_arena_runs(runs_factory, ttl_hours=24, now=fixed_now)
    assert deleted_runs == 1
    assert runs_session.committed is True
    runs_sql = str(runs_session.statements[0].compile(dialect=cast(Any, postgresql.dialect)()))
    assert "DELETE FROM arena_runs" in runs_sql
    assert "arena_runs.session_id IS NOT NULL" in runs_sql
    assert "arena_runs.session_id !=" in runs_sql
    assert "documents.is_demo IS true" in runs_sql

    reports_session = _StubCleanupSession([uuid4(), uuid4()])
    reports_factory = cast(async_sessionmaker[AsyncSession], lambda: reports_session)
    deleted_reports = await purge_expired_private_reports(
        reports_factory, ttl_days=30, now=fixed_now
    )
    assert deleted_reports == 2
    assert reports_session.committed is True
    reports_sql = str(
        reports_session.statements[0].compile(dialect=cast(Any, postgresql.dialect)())
    )
    assert "DELETE FROM benchmark_reports" in reports_sql
    assert "benchmark_reports.is_public IS false" in reports_sql
    assert "benchmark_reports.session_id IS NOT NULL" in reports_sql
    assert "benchmark_reports.session_id !=" in reports_sql

    presets_session = _StubCleanupSession([uuid4()])
    presets_factory = cast(async_sessionmaker[AsyncSession], lambda: presets_session)
    deleted_presets = await purge_expired_private_presets(
        presets_factory, ttl_days=30, now=fixed_now
    )
    assert deleted_presets == 1
    assert presets_session.committed is True
    presets_sql = str(
        presets_session.statements[0].compile(dialect=cast(Any, postgresql.dialect)())
    )
    assert "DELETE FROM config_presets" in presets_sql
    assert "config_presets.is_public IS false" in presets_sql
    assert "config_presets.session_id IS NOT NULL" in presets_sql
    assert "config_presets.session_id !=" in presets_sql
