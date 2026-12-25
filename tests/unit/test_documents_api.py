"""Unit tests for /api/v1/documents and /api/v1/indexes endpoints."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.api.v1.documents import (
    get_indexing_service,
    get_profiler_agent,
    get_query_generator,
)
from chunk_me.api.v1.indexes import get_indexing_service as get_indexes_indexing_service
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.security import create_access_token
from chunk_me.db.models import Document, DocumentIndex
from chunk_me.schemas.chunking import ChunkingConfig, RecursiveConfig, compute_config_hash
from chunk_me.schemas.profiler import DocumentFeatures, ProfilerRecommendation
from chunk_me.services.analyzer import DocumentStructureAnalyzer
from chunk_me.services.query_generator import QueryGenerationError


class _FakeAsyncSession:
    """In-memory AsyncSession substitute backed by explicit Document & DocumentIndex dicts."""

    def __init__(self) -> None:
        self.docs: dict[UUID, Document] = {}
        self.indexes: dict[UUID, DocumentIndex] = {}
        self.next_scalar_queue: list[Any] = []
        self.next_scalars_list: list[Any] = []
        self.deleted: list[Any] = []

    def add(self, obj: Any) -> None:
        now = datetime.now(tz=UTC)
        state = obj.__dict__
        if isinstance(obj, Document):
            if state.get("id") is None:
                obj.id = uuid4()
            if state.get("created_at") is None:
                obj.created_at = now
            if state.get("indexes") is None:
                obj.indexes = []
            self.docs[obj.id] = obj
        elif isinstance(obj, DocumentIndex):
            if state.get("id") is None:
                obj.id = uuid4()
            if state.get("created_at") is None:
                obj.created_at = now
            self.indexes[obj.id] = obj

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def delete(self, obj: Any) -> None:
        self.deleted.append(obj)
        if isinstance(obj, Document):
            self.docs.pop(obj.id, None)
        elif isinstance(obj, DocumentIndex):
            self.indexes.pop(obj.id, None)

    async def get(self, model: Any, ident: UUID) -> Any:
        if model is Document:
            return self.docs.get(ident)
        if model is DocumentIndex:
            return self.indexes.get(ident)
        return None

    async def scalar(self, _stmt: Any) -> Any:
        if self.next_scalar_queue:
            return self.next_scalar_queue.pop(0)
        return None

    async def scalars(self, _stmt: Any) -> list[Any]:
        return list(self.next_scalars_list)


class _StubProfilerAgent:
    def __init__(self, db: _FakeAsyncSession) -> None:
        self._db = db
        self.analyzer = DocumentStructureAnalyzer()

    async def start_profile(
        self,
        *,
        document_id: UUID,
        filename: str,
        content_type: str,
        page_count: int,
        raw_text: str,
        header_footer_blocks_stripped: int = 0,
        header_footer_samples: list[str] | None = None,
        figure_count: int = 0,
        figure_samples: list[str] | None = None,
    ) -> tuple[str, DocumentFeatures, ProfilerRecommendation]:
        _ = document_id
        features = self.analyzer.analyze(
            raw_text=raw_text,
            filename=filename,
            content_type=content_type,
            page_count=page_count,
            header_footer_blocks_stripped=header_footer_blocks_stripped,
            header_footer_samples=header_footer_samples,
            figure_count=figure_count,
            figure_samples=figure_samples,
        )
        rec = self.analyzer.recommend_heuristic(features)
        return "thread-hitl-1", features, rec

    async def get_pending_profile(
        self,
        *,
        thread_id: str,
    ) -> tuple[DocumentFeatures, ProfilerRecommendation] | None:
        if thread_id == "missing-thread":
            return None
        features = self.analyzer.analyze(
            raw_text="# Title\nBody paragraph.",
            filename="user.md",
            content_type="text/markdown",
            page_count=1,
        )
        return features, self.analyzer.recommend_heuristic(features)

    async def approve_and_enqueue(
        self,
        *,
        thread_id: str,
        approved_config: ChunkingConfig,
        name: str | None = None,
    ) -> UUID:
        _ = thread_id
        idx = DocumentIndex(
            id=uuid4(),
            document_id=next(iter(self._db.docs)),
            config_hash=compute_config_hash(approved_config),
            name=name,
            strategy=approved_config.strategy,
            config=approved_config.model_dump(mode="json"),
            status="pending",
            total_chunks=0,
            embedded_chunks=0,
            created_at=datetime.now(tz=UTC),
        )
        self._db.indexes[idx.id] = idx
        return idx.id


class _StubIndexingService:
    def __init__(self, db: _FakeAsyncSession) -> None:
        self._db = db
        self.started: list[UUID] = []

    async def get_or_create_index(
        self,
        _session: AsyncSession,
        *,
        document_id: UUID,
        config: ChunkingConfig,
        name: str | None = None,
    ) -> tuple[DocumentIndex, bool]:
        idx = DocumentIndex(
            id=uuid4(),
            document_id=document_id,
            config_hash=compute_config_hash(config),
            name=name,
            strategy=config.strategy,
            config=config.model_dump(mode="json"),
            status="pending",
            total_chunks=0,
            embedded_chunks=0,
            created_at=datetime.now(tz=UTC),
        )
        self._db.indexes[idx.id] = idx
        return idx, True

    async def retry_failed_index(
        self,
        _session: AsyncSession,
        *,
        index_row: DocumentIndex,
    ) -> None:
        index_row.status = "pending"
        index_row.total_chunks = 0
        index_row.embedded_chunks = 0
        index_row.error_message = None

    def start_background_indexing_for_index(self, *, index_id: UUID) -> None:
        self.started.append(index_id)


def _auth_header(settings: Settings, session_id: str = "sess-a") -> dict[str, str]:
    token, _ = create_access_token(settings, role="demo", session_id=session_id)
    return {"Authorization": f"Bearer {token}"}


def _make_doc(*, session_id: str | None, is_demo: bool, thread_id: str | None = None) -> Document:
    return Document(
        id=uuid4(),
        session_id=session_id,
        is_demo=is_demo,
        filename="demo.md" if is_demo else "user.md",
        content_type="text/markdown",
        byte_size=120,
        sha256="a" * 64,
        raw_text="# Title\nBody",
        page_map=[],
        features=None,
        profiler_thread_id=thread_id,
        created_at=datetime.now(tz=UTC),
        indexes=[],
    )


async def test_documents_upload_approve_and_manual_index_flow(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """Upload pauses at HITL, approve enqueues index, and manual index triggers bg job."""
    fake_db = _FakeAsyncSession()
    profiler = _StubProfilerAgent(fake_db)
    indexer = _StubIndexingService(fake_db)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    test_app.dependency_overrides[get_profiler_agent] = lambda: profiler
    test_app.dependency_overrides[get_indexing_service] = lambda: indexer
    headers = _auth_header(test_settings, session_id="sess-owner")

    try:
        # Unauthenticated upload is rejected
        unauth = await async_client.post(
            "/api/v1/documents/upload",
            files={"file": ("doc.md", b"# Hello\nWorld", "text/markdown")},
        )
        assert unauth.status_code == 401

        # Unsupported extension returns 415
        bad_ext = await async_client.post(
            "/api/v1/documents/upload",
            headers=headers,
            files={"file": ("doc.exe", b"binary", "application/octet-stream")},
        )
        assert bad_ext.status_code == 415

        # Valid markdown upload returns document + features + recommendation + thread_id
        up_resp = await async_client.post(
            "/api/v1/documents/upload",
            headers=headers,
            files={"file": ("notes.md", b"# Intro\nHybrid RAG notes.", "text/markdown")},
        )
        assert up_resp.status_code == 201
        up_body = up_resp.json()
        doc_id = UUID(up_body["document"]["id"])
        assert up_body["thread_id"] == "thread-hitl-1"
        assert up_body["features"]["detected_format"] == "markdown"

        # Approve resumes graph and returns pending DocumentIndex
        doc_obj = fake_db.docs[doc_id]
        assert doc_obj.expires_at is not None
        fake_db.next_scalar_queue.append(doc_obj)
        cfg = RecursiveConfig(chunk_size=256, chunk_overlap=32)
        app_resp = await async_client.post(
            f"/api/v1/documents/{doc_id}/approve",
            headers=headers,
            json={"config": cfg.model_dump(mode="json")},
        )
        assert app_resp.status_code == 200
        assert app_resp.json()["status"] == "pending"
        assert doc_obj.profiler_thread_id is None

        # Manual add-strategy creates a 2nd index and triggers background indexing
        fake_db.next_scalar_queue.append(doc_obj)
        add_resp = await async_client.post(
            f"/api/v1/documents/{doc_id}/indexes",
            headers=headers,
            json={
                "config": {
                    "strategy": "markdown",
                    "headers_to_split_on": ["#", "##"],
                    "max_chunk_size": 400,
                    "strip_headers": False,
                }
            },
        )
        assert add_resp.status_code == 201
        assert len(indexer.started) == 1
    finally:
        test_app.dependency_overrides.clear()


async def test_demo_document_is_immutable_and_index_status_is_session_scoped(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """Demo documents return 403 on delete/approve/add-index; missing indexes return 404."""
    fake_db = _FakeAsyncSession()
    demo_doc = _make_doc(session_id=None, is_demo=True)
    user_doc = _make_doc(session_id="sess-owner", is_demo=False)
    idx = DocumentIndex(
        id=uuid4(),
        document_id=user_doc.id,
        config_hash="c" * 64,
        strategy="recursive",
        config={"strategy": "recursive", "chunk_size": 512, "chunk_overlap": 64},
        status="running",
        total_chunks=10,
        embedded_chunks=4,
        created_at=datetime.now(tz=UTC),
    )

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    test_app.dependency_overrides[get_profiler_agent] = lambda: _StubProfilerAgent(fake_db)
    test_app.dependency_overrides[get_indexing_service] = lambda: _StubIndexingService(fake_db)
    headers = _auth_header(test_settings, session_id="sess-owner")

    try:
        fake_db.next_scalars_list = [demo_doc, user_doc]
        list_resp = await async_client.get("/api/v1/documents", headers=headers)
        assert list_resp.status_code == 200
        assert len(list_resp.json()) == 2

        fake_db.next_scalar_queue.append(demo_doc)
        del_demo = await async_client.delete(
            f"/api/v1/documents/{demo_doc.id}",
            headers=headers,
        )
        assert del_demo.status_code == 403

        fake_db.next_scalar_queue.append(demo_doc)
        add_demo = await async_client.post(
            f"/api/v1/documents/{demo_doc.id}/indexes",
            headers=headers,
            json={"config": {"strategy": "recursive", "chunk_size": 512, "chunk_overlap": 64}},
        )
        assert add_demo.status_code == 403

        # Index polling returns 200 when accessible, 404 when filtered out by session
        fake_db.next_scalar_queue.append(idx)
        poll_ok = await async_client.get(f"/api/v1/indexes/{idx.id}", headers=headers)
        assert poll_ok.status_code == 200
        assert poll_ok.json()["embedded_chunks"] == 4

        fake_db.next_scalar_queue.append(None)
        poll_404 = await async_client.get(f"/api/v1/indexes/{idx.id}", headers=headers)
        assert poll_404.status_code == 404
    finally:
        test_app.dependency_overrides.clear()


async def test_delete_index_enforces_demo_immutability_running_guard_and_session_scope(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """DELETE /indexes/{id} deletes user indexes and guards demo, active, and foreign ones."""
    fake_db = _FakeAsyncSession()
    demo_doc = _make_doc(session_id=None, is_demo=True)
    user_doc = _make_doc(session_id="sess-owner", is_demo=False)

    ready_idx = DocumentIndex(
        id=uuid4(),
        document_id=user_doc.id,
        config_hash="a" * 64,
        strategy="recursive",
        config={"strategy": "recursive", "chunk_size": 512, "chunk_overlap": 64},
        status="ready",
        total_chunks=5,
        embedded_chunks=5,
        document=user_doc,
        created_at=datetime.now(tz=UTC),
    )
    failed_idx = DocumentIndex(
        id=uuid4(),
        document_id=user_doc.id,
        config_hash="b" * 64,
        strategy="semantic",
        config={"strategy": "semantic", "breakpoint_threshold": 0.75, "min_chunk_size": 128},
        status="failed",
        total_chunks=0,
        embedded_chunks=0,
        document=user_doc,
        created_at=datetime.now(tz=UTC),
    )
    running_idx = DocumentIndex(
        id=uuid4(),
        document_id=user_doc.id,
        config_hash="c" * 64,
        strategy="markdown",
        config={"strategy": "markdown", "headers_to_split_on": ["#", "##"]},
        status="running",
        total_chunks=5,
        embedded_chunks=2,
        document=user_doc,
        created_at=datetime.now(tz=UTC),
    )
    pending_idx = DocumentIndex(
        id=uuid4(),
        document_id=user_doc.id,
        config_hash="d" * 64,
        strategy="parent_child",
        config={"strategy": "parent_child", "parent_chunk_size": 1200, "child_chunk_size": 256},
        status="pending",
        total_chunks=0,
        embedded_chunks=0,
        document=user_doc,
        created_at=datetime.now(tz=UTC),
    )
    demo_idx = DocumentIndex(
        id=uuid4(),
        document_id=demo_doc.id,
        config_hash="e" * 64,
        strategy="recursive",
        config={"strategy": "recursive", "chunk_size": 512, "chunk_overlap": 64},
        status="ready",
        total_chunks=8,
        embedded_chunks=8,
        document=demo_doc,
        created_at=datetime.now(tz=UTC),
    )
    for idx in (ready_idx, failed_idx, running_idx, pending_idx, demo_idx):
        fake_db.indexes[idx.id] = idx

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    headers = _auth_header(test_settings, session_id="sess-owner")

    try:
        fake_db.next_scalar_queue.append(ready_idx)
        del_ready = await async_client.delete(f"/api/v1/indexes/{ready_idx.id}", headers=headers)
        assert del_ready.status_code == 204
        assert ready_idx in fake_db.deleted

        fake_db.next_scalar_queue.append(failed_idx)
        del_failed = await async_client.delete(f"/api/v1/indexes/{failed_idx.id}", headers=headers)
        assert del_failed.status_code == 204
        assert failed_idx in fake_db.deleted

        fake_db.next_scalar_queue.append(demo_idx)
        del_demo = await async_client.delete(f"/api/v1/indexes/{demo_idx.id}", headers=headers)
        assert del_demo.status_code == 403

        fake_db.next_scalar_queue.append(running_idx)
        del_running = await async_client.delete(
            f"/api/v1/indexes/{running_idx.id}",
            headers=headers,
        )
        assert del_running.status_code == 409

        fake_db.next_scalar_queue.append(pending_idx)
        del_pending = await async_client.delete(
            f"/api/v1/indexes/{pending_idx.id}",
            headers=headers,
        )
        assert del_pending.status_code == 409

        fake_db.next_scalar_queue.append(None)
        del_404 = await async_client.delete(f"/api/v1/indexes/{uuid4()}", headers=headers)
        assert del_404.status_code == 404
    finally:
        test_app.dependency_overrides.clear()


async def test_get_document_profiler_state_and_retry_failed_index(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """Verify HITL profiler hydration on refresh and POST /indexes/{id}/retry guards."""
    fake_db = _FakeAsyncSession()
    profiler = _StubProfilerAgent(fake_db)
    indexer = _StubIndexingService(fake_db)

    pending_doc = _make_doc(session_id="sess-owner", is_demo=False, thread_id="thread-hitl-1")
    approved_doc = _make_doc(session_id="sess-owner", is_demo=False, thread_id=None)
    demo_doc = _make_doc(session_id=None, is_demo=True, thread_id=None)

    failed_idx = DocumentIndex(
        id=uuid4(),
        document_id=approved_doc.id,
        config_hash="f" * 64,
        strategy="recursive",
        config={"strategy": "recursive", "chunk_size": 512, "chunk_overlap": 64},
        status="failed",
        total_chunks=5,
        embedded_chunks=2,
        error_message="429 RESOURCE_EXHAUSTED",
        document=approved_doc,
        created_at=datetime.now(tz=UTC),
    )
    ready_idx = DocumentIndex(
        id=uuid4(),
        document_id=approved_doc.id,
        config_hash="g" * 64,
        strategy="semantic",
        config={"strategy": "semantic", "breakpoint_threshold": 0.75, "min_chunk_size": 128},
        status="ready",
        total_chunks=4,
        embedded_chunks=4,
        document=approved_doc,
        created_at=datetime.now(tz=UTC),
    )
    demo_failed_idx = DocumentIndex(
        id=uuid4(),
        document_id=demo_doc.id,
        config_hash="h" * 64,
        strategy="recursive",
        config={"strategy": "recursive", "chunk_size": 512, "chunk_overlap": 64},
        status="failed",
        total_chunks=0,
        embedded_chunks=0,
        document=demo_doc,
        created_at=datetime.now(tz=UTC),
    )

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    test_app.dependency_overrides[get_profiler_agent] = lambda: profiler
    test_app.dependency_overrides[get_indexes_indexing_service] = lambda: indexer
    headers = _auth_header(test_settings, session_id="sess-owner")

    try:
        fake_db.next_scalar_queue.append(pending_doc)
        prof_ok = await async_client.get(
            f"/api/v1/documents/{pending_doc.id}/profiler",
            headers=headers,
        )
        assert prof_ok.status_code == 200
        prof_body = prof_ok.json()
        assert prof_body["document_id"] == str(pending_doc.id)
        assert prof_body["thread_id"] == "thread-hitl-1"
        assert "recommended_config" in prof_body["recommendation"]

        fake_db.next_scalar_queue.append(approved_doc)
        prof_no_thread = await async_client.get(
            f"/api/v1/documents/{approved_doc.id}/profiler",
            headers=headers,
        )
        assert prof_no_thread.status_code == 404

        fake_db.next_scalar_queue.append(failed_idx)
        retry_ok = await async_client.post(
            f"/api/v1/indexes/{failed_idx.id}/retry",
            headers=headers,
        )
        assert retry_ok.status_code == 200
        retry_body = retry_ok.json()
        assert retry_body["status"] == "pending"
        assert retry_body["error_message"] is None
        assert indexer.started == [failed_idx.id]

        fake_db.next_scalar_queue.append(ready_idx)
        retry_ready = await async_client.post(
            f"/api/v1/indexes/{ready_idx.id}/retry",
            headers=headers,
        )
        assert retry_ready.status_code == 409

        fake_db.next_scalar_queue.append(demo_failed_idx)
        retry_demo = await async_client.post(
            f"/api/v1/indexes/{demo_failed_idx.id}/retry",
            headers=headers,
        )
        assert retry_demo.status_code == 403

        fake_db.next_scalar_queue.append(None)
        retry_404 = await async_client.post(
            f"/api/v1/indexes/{uuid4()}/retry",
            headers=headers,
        )
        assert retry_404.status_code == 404
    finally:
        test_app.dependency_overrides.clear()


async def test_admin_upload_sets_no_expiration(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """Admin-uploaded documents keep ``expires_at=None`` and bind to the stable admin session."""
    fake_db = _FakeAsyncSession()
    profiler = _StubProfilerAgent(fake_db)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    test_app.dependency_overrides[get_profiler_agent] = lambda: profiler
    admin_token, claims = create_access_token(test_settings, role="admin")
    headers = {"Authorization": f"Bearer {admin_token}"}

    try:
        resp = await async_client.post(
            "/api/v1/documents/upload",
            headers=headers,
            files={"file": ("admin-spec.md", b"# Admin Spec\nPermanent doc.", "text/markdown")},
        )
        assert resp.status_code == 201
        doc_id = UUID(resp.json()["document"]["id"])
        doc_obj = fake_db.docs[doc_id]
        assert claims.session_id == "admin"
        assert doc_obj.session_id == "admin"
        assert doc_obj.expires_at is None
    finally:
        test_app.dependency_overrides.clear()


async def test_upload_bounded_size_and_demo_document_cap(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """Oversized uploads fail with 413 and demo sessions cap active uploads at 5 docs."""
    from chunk_me.core.security import get_app_settings

    fake_db = _FakeAsyncSession()
    profiler = _StubProfilerAgent(fake_db)
    constrained_settings = test_settings.model_copy(
        update={
            "max_upload_bytes": 1024,
            "max_demo_session_documents": 2,
        }
    )

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    previous_settings = test_app.state.settings
    test_app.state.settings = constrained_settings
    test_app.dependency_overrides[get_db_session] = _override_db
    test_app.dependency_overrides[get_profiler_agent] = lambda: profiler
    test_app.dependency_overrides[get_app_settings] = lambda: constrained_settings

    demo_token, _ = create_access_token(
        constrained_settings,
        role="demo",
        session_id="sess-capped",
    )
    demo_headers = {"Authorization": f"Bearer {demo_token}"}

    try:
        # 1. Streaming upload above max_upload_bytes fails with 413
        too_big = await async_client.post(
            "/api/v1/documents/upload",
            headers=demo_headers,
            files={"file": ("huge.md", b"x" * 2048, "text/markdown")},
        )
        assert too_big.status_code == 413

        # 2. Declared Content-Length above max_upload_bytes + multipart overhead fails early (413)
        early_413 = await async_client.post(
            "/api/v1/documents/upload",
            headers={**demo_headers, "Content-Length": str(2_000_000)},
            content=b"small-body",
        )
        assert early_413.status_code == 413

        # 3. Demo session hits 429 once existing document count >= max_demo_session_documents
        fake_db.next_scalar_queue.append(0)
        first = await async_client.post(
            "/api/v1/documents/upload",
            headers=demo_headers,
            files={"file": ("one.md", b"# One\nDoc", "text/markdown")},
        )
        assert first.status_code == 201

        fake_db.next_scalar_queue.append(2)
        capped = await async_client.post(
            "/api/v1/documents/upload",
            headers=demo_headers,
            files={"file": ("two.md", b"# Two\nDoc", "text/markdown")},
        )
        assert capped.status_code == 429
        assert "limit reached" in capped.json()["detail"].lower()

        # 4. Admin uploads bypass the demo session document cap
        admin_token, _ = create_access_token(constrained_settings, role="admin")
        admin_resp = await async_client.post(
            "/api/v1/documents/upload",
            headers={"Authorization": f"Bearer {admin_token}"},
            files={"file": ("admin.md", b"# Admin\nDoc", "text/markdown")},
        )
        assert admin_resp.status_code == 201
    finally:
        test_app.state.settings = previous_settings
        test_app.dependency_overrides.clear()


async def test_suggest_questions_sanitizes_query_generation_error_detail(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    fake_db = _FakeAsyncSession()
    doc = _make_doc(session_id="sess-qgen", is_demo=False)
    fake_db.docs[doc.id] = doc
    fake_db.next_scalar_queue.append(doc)

    class _FailingQueryGenerator:
        async def suggest_questions(self, **_kwargs: Any) -> Any:
            raise QueryGenerationError(
                "Upstream failed with key sk-or-v1-secret123456 and Bearer secret.jwt.token"
            )

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    test_app.dependency_overrides[get_query_generator] = lambda: _FailingQueryGenerator()
    headers = _auth_header(test_settings, session_id="sess-qgen")
    try:
        resp = await async_client.post(
            f"/api/v1/documents/{doc.id}/suggest-questions",
            headers=headers,
        )
    finally:
        test_app.dependency_overrides.clear()

    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "sk-or-v1-secret123456" not in detail
    assert "secret.jwt.token" not in detail
    assert "[REDACTED]" in detail


async def test_create_index_stores_custom_name_without_changing_config_hash(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    fake_db = _FakeAsyncSession()
    doc = _make_doc(session_id="sess-name", is_demo=False)
    fake_db.docs[doc.id] = doc
    fake_db.next_scalar_queue.append(doc)
    stub_indexer = _StubIndexingService(fake_db)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    test_app.dependency_overrides[get_indexing_service] = lambda: stub_indexer
    headers = _auth_header(test_settings, session_id="sess-name")
    cfg = RecursiveConfig(chunk_size=512, chunk_overlap=64)
    try:
        resp = await async_client.post(
            f"/api/v1/documents/{doc.id}/indexes",
            headers=headers,
            json={"config": cfg.model_dump(mode="json"), "name": "  My Baseline 512  "},
        )
    finally:
        test_app.dependency_overrides.clear()

    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "My Baseline 512"
    assert body["config_hash"] == compute_config_hash(cfg)


async def test_patch_index_renames_clears_and_blocks_demo(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    fake_db = _FakeAsyncSession()
    user_doc = _make_doc(session_id="sess-rename", is_demo=False)
    demo_doc = _make_doc(session_id=None, is_demo=True)
    cfg = RecursiveConfig(chunk_size=512, chunk_overlap=64)
    user_idx = DocumentIndex(
        id=uuid4(),
        document_id=user_doc.id,
        config_hash=compute_config_hash(cfg),
        name=None,
        strategy=cfg.strategy,
        config=cfg.model_dump(mode="json"),
        status="ready",
        total_chunks=5,
        embedded_chunks=5,
        created_at=datetime.now(tz=UTC),
    )
    user_idx.document = user_doc
    demo_idx = DocumentIndex(
        id=uuid4(),
        document_id=demo_doc.id,
        config_hash=compute_config_hash(cfg),
        name="Demo Default",
        strategy=cfg.strategy,
        config=cfg.model_dump(mode="json"),
        status="ready",
        total_chunks=5,
        embedded_chunks=5,
        created_at=datetime.now(tz=UTC),
    )
    demo_idx.document = demo_doc
    fake_db.docs[user_doc.id] = user_doc
    fake_db.docs[demo_doc.id] = demo_doc
    fake_db.indexes[user_idx.id] = user_idx
    fake_db.indexes[demo_idx.id] = demo_idx

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    headers = _auth_header(test_settings, session_id="sess-rename")
    try:
        fake_db.next_scalar_queue.append(user_idx)
        renamed = await async_client.patch(
            f"/api/v1/indexes/{user_idx.id}",
            headers=headers,
            json={"name": "  Tech Docs 512  "},
        )
        assert renamed.status_code == 200
        assert renamed.json()["name"] == "Tech Docs 512"

        fake_db.next_scalar_queue.append(user_idx)
        noop = await async_client.patch(
            f"/api/v1/indexes/{user_idx.id}",
            headers=headers,
            json={},
        )
        assert noop.status_code == 200
        assert noop.json()["name"] == "Tech Docs 512"

        fake_db.next_scalar_queue.append(user_idx)
        cleared = await async_client.patch(
            f"/api/v1/indexes/{user_idx.id}",
            headers=headers,
            json={"name": "   "},
        )
        assert cleared.status_code == 200
        assert cleared.json()["name"] is None

        fake_db.next_scalar_queue.append(None)
        missing = await async_client.patch(
            f"/api/v1/indexes/{uuid4()}",
            headers=headers,
            json={"name": "Missing"},
        )
        assert missing.status_code == 404

        fake_db.next_scalar_queue.append(demo_idx)
        blocked = await async_client.patch(
            f"/api/v1/indexes/{demo_idx.id}",
            headers=headers,
            json={"name": "Hack"},
        )
        assert blocked.status_code == 403
    finally:
        test_app.dependency_overrides.clear()


async def test_approve_document_index_passes_custom_name(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    fake_db = _FakeAsyncSession()
    doc = _make_doc(session_id="sess-approve-name", is_demo=False)
    doc.profiler_thread_id = "thread-hitl-1"
    fake_db.docs[doc.id] = doc
    fake_db.next_scalar_queue.append(doc)
    stub_profiler = _StubProfilerAgent(fake_db)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    test_app.dependency_overrides[get_profiler_agent] = lambda: stub_profiler
    headers = _auth_header(test_settings, session_id="sess-approve-name")
    cfg = RecursiveConfig(chunk_size=512, chunk_overlap=64)
    try:
        resp = await async_client.post(
            f"/api/v1/documents/{doc.id}/approve",
            headers=headers,
            json={"config": cfg.model_dump(mode="json"), "name": "  Approved Name  "},
        )
    finally:
        test_app.dependency_overrides.clear()

    assert resp.status_code == 200
    assert resp.json()["name"] == "Approved Name"
    assert resp.json()["config_hash"] == compute_config_hash(cfg)


async def test_dismiss_document_profiler_clears_thread_id_and_is_idempotent(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    fake_db = _FakeAsyncSession()
    doc = _make_doc(session_id="sess-dismiss", is_demo=False)
    doc.profiler_thread_id = "thread-hitl-dismiss"
    fake_db.docs[doc.id] = doc
    stub_profiler = _StubProfilerAgent(fake_db)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    test_app.dependency_overrides[get_profiler_agent] = lambda: stub_profiler
    headers = _auth_header(test_settings, session_id="sess-dismiss")
    try:
        fake_db.next_scalar_queue.append(doc)
        first = await async_client.delete(f"/api/v1/documents/{doc.id}/profiler", headers=headers)
        assert first.status_code == 204
        assert fake_db.docs[doc.id].profiler_thread_id is None

        fake_db.next_scalar_queue.append(doc)
        repeat = await async_client.delete(f"/api/v1/documents/{doc.id}/profiler", headers=headers)
        assert repeat.status_code == 204

        fake_db.next_scalar_queue.append(doc)
        state = await async_client.get(f"/api/v1/documents/{doc.id}/profiler", headers=headers)
        assert state.status_code == 404
    finally:
        test_app.dependency_overrides.clear()


async def test_dismiss_document_profiler_enforces_demo_and_session_isolation(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    fake_db = _FakeAsyncSession()
    demo_doc = _make_doc(session_id=None, is_demo=True)
    demo_doc.profiler_thread_id = "thread-demo"
    fake_db.docs[demo_doc.id] = demo_doc

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    headers = _auth_header(test_settings, session_id="sess-other")
    try:
        fake_db.next_scalar_queue.append(demo_doc)
        demo_resp = await async_client.delete(
            f"/api/v1/documents/{demo_doc.id}/profiler",
            headers=headers,
        )
        assert demo_resp.status_code == 403
        assert demo_doc.profiler_thread_id == "thread-demo"

        fake_db.next_scalar_queue.append(None)
        missing_resp = await async_client.delete(
            f"/api/v1/documents/{uuid4()}/profiler",
            headers=headers,
        )
        assert missing_resp.status_code == 404
    finally:
        test_app.dependency_overrides.clear()


async def test_create_document_index_clears_pending_profiler_thread_id(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    fake_db = _FakeAsyncSession()
    doc = _make_doc(session_id="sess-manual-idx", is_demo=False)
    doc.profiler_thread_id = "thread-hitl-manual"
    fake_db.docs[doc.id] = doc
    fake_db.next_scalar_queue.append(doc)
    stub_indexing = _StubIndexingService(fake_db)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield fake_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    test_app.dependency_overrides[get_indexing_service] = lambda: stub_indexing
    headers = _auth_header(test_settings, session_id="sess-manual-idx")
    cfg = RecursiveConfig(chunk_size=512, chunk_overlap=64)
    try:
        resp = await async_client.post(
            f"/api/v1/documents/{doc.id}/indexes",
            headers=headers,
            json={"config": cfg.model_dump(mode="json"), "name": "Manual Baseline"},
        )
    finally:
        test_app.dependency_overrides.clear()

    assert resp.status_code == 201
    assert fake_db.docs[doc.id].profiler_thread_id is None
    assert len(stub_indexing.started) == 1
