"""Live PostgreSQL integration tests for M24 deferred TOAST loading & generated flags."""

import os
from collections.abc import AsyncIterator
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
from chunk_me.core.database import create_session_factory, prepare_asyncpg_engine_args
from chunk_me.db.models import Document
from chunk_me.schemas.documents import DocumentSummary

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
    finally:
        async with pg_session_factory() as session:
            row = await session.get(Document, doc_id)
            if row is not None:
                await session.delete(row)
                await session.commit()
