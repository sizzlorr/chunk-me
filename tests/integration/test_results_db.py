"""Live PostgreSQL integration tests for persisted BenchmarkReport CRUD & TTL immunity."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.integration.conftest import (
    make_eval_payload,
    make_retrieval_snapshot,
    make_side_metrics,
)

from chunk_me.core.cleanup import purge_expired_session_documents
from chunk_me.core.config import Settings
from chunk_me.db.models import ArenaRun, BenchmarkReport, Document, DocumentIndex
from chunk_me.schemas.auth import SessionClaims
from chunk_me.schemas.results import (
    BenchmarkReportCreate,
    BenchmarkReportRunTag,
    BenchmarkReportUpdate,
)
from chunk_me.services.results import (
    ReportNotFoundError,
    create_report,
    delete_report,
    get_report_for_session,
    list_reports,
    update_report,
)

pytestmark = pytest.mark.asyncio(loop_scope="session")


def _db_test_settings() -> Settings:
    return Settings(
        app_env="test",
        jwt_secret_key=SecretStr("test-jwt-secret-key-at-least-32-bytes-long"),
        langfuse_host="https://cloud.langfuse.com",
        langfuse_project_id="proj-test",
    )


def _session(session_id: str, role: str = "demo") -> SessionClaims:
    now = int(datetime.now(tz=UTC).timestamp())
    return SessionClaims(
        sub=f"session:{session_id}",
        session_id=session_id,
        role="admin" if role == "admin" else "demo",
        iat=now,
        exp=now + 3600,
    )


async def test_benchmark_reports_postgres_crud_visibility_and_ttl_immunity(
    pg_session_factory: async_sessionmaker[AsyncSession],
    track_document_cleanup: list[UUID],
) -> None:
    """Verify report creation from ArenaRuns, slug collisions, visibility, and TTL independence."""
    doc_id = uuid4()
    track_document_cleanup.append(doc_id)
    idx_a_id = uuid4()
    idx_b_id = uuid4()
    run_id = uuid4()
    owner_session_id = f"sess-owner-{uuid4().hex}"
    other_session_id = f"sess-other-{uuid4().hex}"
    created_report_ids: list[UUID] = []

    owner_claims = _session(owner_session_id, "demo")
    other_claims = _session(other_session_id, "demo")
    admin_claims = _session("admin", "admin")
    settings = _db_test_settings()
    cid = uuid4()

    try:
        async with pg_session_factory() as db:
            db.add(
                Document(
                    id=doc_id,
                    session_id=owner_session_id,
                    is_demo=False,
                    filename="ttl-test-spec.pdf",
                    content_type="application/pdf",
                    byte_size=512,
                    sha256=uuid4().hex * 2,
                    raw_text="Uptime SLA is 99.95%.",
                    page_map=[{"page": 1, "start_char": 0, "end_char": 21}],
                    features={"page_count": 1, "estimated_tokens": 6},
                    expires_at=datetime.now(tz=UTC) - timedelta(hours=1),
                )
            )
            db.add_all(
                [
                    DocumentIndex(
                        id=idx_a_id,
                        document_id=doc_id,
                        strategy="recursive",
                        config={"strategy": "recursive"},
                        config_hash=uuid4().hex,
                        status="ready",
                        total_chunks=1,
                        embedded_chunks=1,
                    ),
                    DocumentIndex(
                        id=idx_b_id,
                        document_id=doc_id,
                        strategy="markdown",
                        config={"strategy": "markdown"},
                        config_hash=uuid4().hex,
                        status="ready",
                        total_chunks=1,
                        embedded_chunks=1,
                    ),
                ]
            )
            await db.flush()
            db.add(
                ArenaRun(
                    id=run_id,
                    session_id=owner_session_id,
                    document_id=doc_id,
                    mode="strategy_comparison",
                    query="What is the SLA uptime?",
                    index_a_id=idx_a_id,
                    index_b_id=idx_b_id,
                    model_a="gemini-3.5-flash-lite",
                    model_b="gemini-3.5-flash-lite",
                    retrieval_a=make_retrieval_snapshot(
                        "recursive",
                        chunks=[
                            {
                                "chunk_id": str(cid),
                                "source_chunk_id": str(cid),
                                "chunk_level": "standard",
                                "chunk_index": 0,
                                "content": "Uptime SLA is 99.95%.",
                                "token_count": 6,
                                "page_number": 1,
                                "rrf_score": 0.032,
                                "raw_rank": 1,
                                "final_rank": 1,
                            }
                        ],
                    ),
                    retrieval_b=None,
                    response_a="99.95% [1].",
                    response_b="99.95% [1].",
                    metrics_a=make_side_metrics(
                        "a", "gemini-3.5-flash-lite", ttft_ms=90.0, total_ms=250.0, cost_usd=0.0004
                    ),
                    metrics_b=make_side_metrics(
                        "b", "gemini-3.5-flash-lite", ttft_ms=110.0, total_ms=290.0, cost_usd=0.0005
                    ),
                    eval_result=make_eval_payload(winner="tie"),
                    langfuse_trace_id="trace-m18-integration",
                )
            )
            await db.commit()

            unique_title = f"M18 Integration Suite {uuid4().hex[:8]}"
            created_1 = await create_report(
                db,
                body=BenchmarkReportCreate(
                    title=unique_title,
                    is_public=False,
                    conclusions_md="Initial conclusion.",
                    side_a_label="Recursive",
                    side_b_label="Markdown",
                    arena_run_ids=[run_id],
                    run_tags=[
                        BenchmarkReportRunTag(
                            run_id=run_id,
                            expected_pages=[1],
                            expected_facts=["99.95%"],
                        )
                    ],
                ),
                session=owner_claims,
                settings=settings,
            )
            created_report_ids.append(created_1.id)
            assert created_1.slug is not None
            assert created_1.document_filename == "ttl-test-spec.pdf"
            assert created_1.payload.runs[0].langfuse_trace_url is not None
            assert created_1.payload.runs[0].expected_pages == [1]

            created_2 = await create_report(
                db,
                body=BenchmarkReportCreate(
                    title=unique_title,
                    document_filename="ttl-test-spec.pdf",
                    is_public=True,
                    payload=created_1.payload,
                ),
                session=admin_claims,
                settings=settings,
            )
            created_report_ids.append(created_2.id)
            assert created_2.slug == f"{created_1.slug}-2"

            by_uuid = await get_report_for_session(
                db, id_or_slug=str(created_1.id), session=owner_claims
            )
            by_slug = await get_report_for_session(
                db, id_or_slug=created_1.slug, session=owner_claims
            )
            assert by_uuid.id == by_slug.id

            with pytest.raises(ReportNotFoundError):
                await get_report_for_session(db, id_or_slug=created_1.slug, session=None)
            with pytest.raises(ReportNotFoundError):
                await get_report_for_session(db, id_or_slug=created_1.slug, session=other_claims)

            other_visible = await list_reports(db, session=other_claims, limit=50)
            other_ids = {item.id for item in other_visible}
            assert created_2.id in other_ids
            assert created_1.id not in other_ids

            updated = await update_report(
                db,
                id_or_slug=created_1.slug,
                body=BenchmarkReportUpdate(conclusions_md="Updated conclusion."),
                session=owner_claims,
            )
            assert updated.conclusions_md == "Updated conclusion."

        # Trigger TTL cleanup: Document & ArenaRun are deleted, BenchmarkReport MUST survive.
        deleted_docs = await purge_expired_session_documents(pg_session_factory)
        assert deleted_docs >= 1

        async with pg_session_factory() as db:
            assert await db.scalar(select(Document.id).where(Document.id == doc_id)) is None
            assert await db.scalar(select(ArenaRun.id).where(ArenaRun.id == run_id)) is None

            survived = await get_report_for_session(
                db,
                id_or_slug=str(created_report_ids[0]),
                session=owner_claims,
            )
            assert survived.conclusions_md == "Updated conclusion."
            assert survived.payload.runs[0].query == "What is the SLA uptime?"
            assert survived.payload.runs[0].retrieval_a is not None
            assert len(survived.payload.runs[0].retrieval_a.chunks) == 1

            await delete_report(
                db,
                id_or_slug=str(created_report_ids[0]),
                session=owner_claims,
            )
            with pytest.raises(ReportNotFoundError):
                await get_report_for_session(
                    db,
                    id_or_slug=str(created_report_ids[0]),
                    session=owner_claims,
                )
    finally:
        if created_report_ids:
            async with pg_session_factory() as db:
                await db.execute(
                    delete(BenchmarkReport).where(BenchmarkReport.id.in_(created_report_ids))
                )
                await db.commit()
