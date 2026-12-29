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
    done = asyncio.Event()

    async def _fake_purge(
        _session_factory: async_sessionmaker[AsyncSession],
        *,
        now: datetime | None = None,
    ) -> int:
        nonlocal calls
        _ = now
        calls += 1
        if calls >= 3:
            done.set()
        if calls == 1:
            raise RuntimeError("transient DB error")
        return 1

    orig_sleep = asyncio.sleep

    async def _fast_sleep(_seconds: float) -> None:
        await orig_sleep(0)

    monkeypatch.setattr(cleanup_module, "purge_expired_session_documents", _fake_purge)
    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)

    dummy_factory = cast(async_sessionmaker[AsyncSession], lambda: None)
    worker = SessionCleanupWorker(dummy_factory, interval_seconds=1)
    worker.start()

    await asyncio.wait_for(done.wait(), timeout=2.0)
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


@pytest.mark.parametrize(
    ("purge_fn", "extra_kwargs", "expected_snippets"),
    [
        (
            purge_expired_demo_arena_runs,
            {"ttl_hours": 24},
            (
                "DELETE FROM arena_runs",
                "arena_runs.session_id IS NOT NULL",
                "arena_runs.session_id !=",
                "documents.is_demo IS true",
            ),
        ),
        (
            purge_expired_private_reports,
            {"ttl_days": 30},
            (
                "DELETE FROM benchmark_reports",
                "benchmark_reports.is_public IS false",
                "benchmark_reports.session_id IS NOT NULL",
                "benchmark_reports.session_id !=",
            ),
        ),
        (
            purge_expired_private_presets,
            {"ttl_days": 30},
            (
                "DELETE FROM config_presets",
                "config_presets.is_public IS false",
                "config_presets.session_id IS NOT NULL",
                "config_presets.session_id !=",
            ),
        ),
    ],
)
async def test_purge_expired_helpers_compile_safety_predicates(
    purge_fn: Any,
    extra_kwargs: dict[str, Any],
    expected_snippets: tuple[str, ...],
) -> None:
    fixed_now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    session = _StubCleanupSession([uuid4()])
    factory = cast(async_sessionmaker[AsyncSession], lambda: session)
    deleted = await purge_fn(factory, now=fixed_now, **extra_kwargs)
    assert deleted == 1
    assert session.committed is True
    compiled = str(session.statements[0].compile(dialect=cast(Any, postgresql.dialect)()))
    for snippet in expected_snippets:
        assert snippet in compiled


async def test_session_cleanup_worker_default_interval_and_decoupled_stale_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dummy_factory = cast(async_sessionmaker[AsyncSession], lambda: None)
    default_worker = SessionCleanupWorker(dummy_factory)
    assert default_worker._interval_seconds == 21600

    observed_timeouts: list[int] = []
    done = asyncio.Event()

    async def _fake_purge(
        _session_factory: async_sessionmaker[AsyncSession],
        *,
        now: datetime | None = None,
    ) -> int:
        _ = now
        return 0

    async def _fake_recover(
        _session_factory: async_sessionmaker[AsyncSession],
        *,
        older_than_seconds: int = 900,
        now: datetime | None = None,
    ) -> int:
        _ = now
        observed_timeouts.append(older_than_seconds)
        done.set()
        return 0

    orig_sleep = asyncio.sleep

    async def _fast_sleep(_seconds: float) -> None:
        await orig_sleep(0)

    monkeypatch.setattr(cleanup_module, "purge_expired_session_documents", _fake_purge)
    monkeypatch.setattr(cleanup_module, "recover_stale_indexes", _fake_recover)
    monkeypatch.setattr(asyncio, "sleep", _fast_sleep)

    worker = SessionCleanupWorker(
        dummy_factory,
        interval_seconds=21600,
        stale_index_timeout_seconds=900,
    )
    assert worker._interval_seconds == 21600
    worker.start()

    await asyncio.wait_for(done.wait(), timeout=2.0)
    await worker.stop()
    assert observed_timeouts[0] == 900
