"""Unit tests for Arena HTTP routes, auth scoping, pagination, models, and benchmarks SQL."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.api.v1.arena import get_arena_service
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.model_catalog import MODEL_CATALOG
from chunk_me.core.security import create_access_token
from chunk_me.db.models import ArenaRun
from chunk_me.schemas.arena import (
    ArenaBenchmarksResponse,
    ArenaModeCounts,
    ArenaStreamRequest,
    BenchmarkBucket,
)
from chunk_me.services.retrieval import IndexNotFoundError, IndexNotReadyError
from tests.unit.arena_fixtures import make_arena_run, parse_sse_frames


async def test_arena_http_endpoints_auth_validation_and_sse(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """HTTP routes enforce auth, validate indexes before streaming, and emit SSE frames."""
    token, _ = create_access_token(test_settings, role="demo", session_id="sess-http")
    headers = {"Authorization": f"Bearer {token}"}
    doc_id = uuid4()
    idx_a = uuid4()

    unauth = await async_client.get("/api/v1/models")
    assert unauth.status_code == 401

    models_resp = await async_client.get("/api/v1/models", headers=headers)
    assert models_resp.status_code == 200
    models_body = models_resp.json()
    assert len(models_body) >= 5
    assert all(m["available"] is False for m in models_body)
    assert {m["id"]: m["supports_temperature"] for m in models_body} == {
        spec.id: spec.supports_temperature for spec in MODEL_CATALOG
    }

    class _FakeDb:
        async def scalars(self, _stmt: Any) -> list[ArenaRun]:
            return [
                ArenaRun(
                    id=uuid4(),
                    session_id="sess-http",
                    document_id=doc_id,
                    mode="model_comparison",
                    query="Test query",
                    index_a_id=idx_a,
                    index_b_id=None,
                    model_a="gemini-3.5-flash-lite",
                    model_b="openai/gpt-4.1-mini",
                    retrieval_a={
                        "chunks": [],
                        "telemetry": {
                            "embed_ms": 1.0,
                            "db_search_ms": 2.0,
                            "rerank_ms": 0.0,
                            "total_ms": 3.0,
                            "dense_candidates": 0,
                            "sparse_candidates": 0,
                            "fused_candidates": 0,
                            "hydrated_candidates": 0,
                            "reranker_enabled": False,
                            "strategy": "recursive",
                        },
                    },
                    retrieval_b=None,
                    response_a="Answer A",
                    response_b="Answer B",
                    metrics_a={
                        "side": "a",
                        "model": "gemini-3.5-flash-lite",
                        "ttft_ms": 50.0,
                        "total_ms": 100.0,
                        "input_tokens": 10,
                        "output_tokens": 5,
                        "cost_usd": 0.0001,
                    },
                    metrics_b={
                        "side": "b",
                        "model": "openai/gpt-4.1-mini",
                        "ttft_ms": 60.0,
                        "total_ms": 120.0,
                        "input_tokens": 10,
                        "output_tokens": 5,
                        "cost_usd": 0.0001,
                    },
                    eval_result=None,
                    langfuse_trace_id="trace-http-123",
                    created_at=datetime.now(tz=UTC),
                )
            ]

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield _FakeDb()  # type: ignore[misc]

    class _StubArenaService:
        def __init__(self, *, validate_error: Exception | None = None) -> None:
            self._validate_error = validate_error

        async def validate_indexes(
            self,
            _db: AsyncSession,
            *,
            request: ArenaStreamRequest,
            session_id: str,
        ) -> None:
            _ = (request, session_id)
            if self._validate_error is not None:
                raise self._validate_error

        async def stream_run(
            self,
            _request: ArenaStreamRequest,
            *,
            session_id: str,
        ) -> AsyncIterator[str]:
            _ = session_id
            yield 'event: run_started\ndata: {"run_id":"1"}\n\n'
            yield 'event: done\ndata: {"run_id":"1"}\n\n'

    test_app.state.settings = test_settings.model_copy(
        update={"langfuse_project_id": "proj-http-1"}
    )
    test_app.dependency_overrides[get_db_session] = _override_db
    try:
        runs_resp = await async_client.get(
            f"/api/v1/arena/runs?document_id={doc_id}",
            headers=headers,
        )
        assert runs_resp.status_code == 200
        runs_body = runs_resp.json()
        assert len(runs_body) == 1
        assert runs_body[0]["langfuse_trace_id"] == "trace-http-123"
        assert (
            runs_body[0]["langfuse_trace_url"]
            == "https://cloud.langfuse.com/project/proj-http-1/traces/trace-http-123"
        )

        req_payload = {
            "document_id": str(doc_id),
            "mode": "model_comparison",
            "query": "Test query",
            "index_a_id": str(idx_a),
            "model_a": "gemini-3.5-flash-lite",
            "model_b": "openai/gpt-4.1-mini",
        }

        test_app.dependency_overrides[get_arena_service] = lambda: _StubArenaService(
            validate_error=IndexNotFoundError("not found")
        )
        r404 = await async_client.post("/api/v1/arena/stream", headers=headers, json=req_payload)
        assert r404.status_code == 404

        test_app.dependency_overrides[get_arena_service] = lambda: _StubArenaService(
            validate_error=IndexNotReadyError("not ready")
        )
        r409 = await async_client.post("/api/v1/arena/stream", headers=headers, json=req_payload)
        assert r409.status_code == 409

        test_app.dependency_overrides[get_arena_service] = lambda: _StubArenaService()
        r200 = await async_client.post("/api/v1/arena/stream", headers=headers, json=req_payload)
        assert r200.status_code == 200
        assert r200.headers["content-type"].startswith("text/event-stream")
        frames = parse_sse_frames(r200.text)
        assert [name for name, _ in frames] == ["run_started", "done"]
    finally:
        test_app.dependency_overrides.clear()


@pytest.mark.parametrize("target", ["clear", "single"])
async def test_delete_arena_runs_enforces_auth_and_session_scope(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
    target: str,
) -> None:
    """DELETE /arena/runs and /arena/runs/{id} enforce 401/404/204 and session scoping."""
    doc_id = uuid4()
    run_id = uuid4()
    url = (
        f"/api/v1/arena/runs?document_id={doc_id}"
        if target == "clear"
        else f"/api/v1/arena/runs/{run_id}"
    )
    token, _ = create_access_token(test_settings, role="demo", session_id=f"sess-{target}")
    headers = {"Authorization": f"Bearer {token}"}

    unauth = await async_client.delete(url)
    assert unauth.status_code == 401

    dummy_run = make_arena_run(
        run_id=run_id,
        session_id=f"sess-{target}",
        document_id=doc_id,
        retrieval_a={},
        metrics_a={},
        metrics_b={},
    )

    class _DeleteSession:
        def __init__(self, *, found: bool) -> None:
            self._found = found
            self.executed: list[Any] = []
            self.deleted: list[Any] = []
            self.committed = False

        async def scalar(self, _stmt: Any) -> Any:
            if not self._found:
                return None
            return doc_id if target == "clear" else dummy_run

        async def execute(self, stmt: Any) -> None:
            self.executed.append(stmt)

        async def delete(self, obj: Any) -> None:
            self.deleted.append(obj)

        async def commit(self) -> None:
            self.committed = True

    try:
        missing_db = _DeleteSession(found=False)

        async def _override_missing() -> AsyncIterator[AsyncSession]:
            yield missing_db  # type: ignore[misc]

        test_app.dependency_overrides[get_db_session] = _override_missing
        r404 = await async_client.delete(url, headers=headers)
        assert r404.status_code == 404
        assert missing_db.executed == []
        assert missing_db.deleted == []
        assert missing_db.committed is False

        ok_db = _DeleteSession(found=True)

        async def _override_ok() -> AsyncIterator[AsyncSession]:
            yield ok_db  # type: ignore[misc]

        test_app.dependency_overrides[get_db_session] = _override_ok
        r204 = await async_client.delete(url, headers=headers)
        assert r204.status_code == 204
        assert ok_db.committed is True
        if target == "clear":
            assert len(ok_db.executed) == 1
        else:
            assert ok_db.deleted == [dummy_run]
    finally:
        test_app.dependency_overrides.clear()


async def test_list_arena_runs_supports_cursor_pagination(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """GET /api/v1/arena/runs supports before_created_at/before_id cursor pagination."""
    doc_id = uuid4()
    cursor_id = uuid4()
    token, _ = create_access_token(test_settings, role="demo", session_id="sess-cursor")
    headers = {"Authorization": f"Bearer {token}"}

    class _CursorSession:
        def __init__(self) -> None:
            self.statements: list[Any] = []

        async def scalars(self, stmt: Any) -> list[ArenaRun]:
            self.statements.append(stmt)
            return []

    cursor_db = _CursorSession()

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield cursor_db  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    try:
        r200 = await async_client.get(
            f"/api/v1/arena/runs?document_id={doc_id}&limit=11"
            f"&before_created_at=2026-12-10T20:00:00Z&before_id={cursor_id}",
            headers=headers,
        )
        assert r200.status_code == 200
        assert r200.json() == []
        assert len(cursor_db.statements) == 1
        sql_text = str(cursor_db.statements[0])
        assert "arena_runs.created_at <" in sql_text
        assert "arena_runs.id <" in sql_text

        r422 = await async_client.get(
            f"/api/v1/arena/runs?document_id={doc_id}&before_created_at=not-a-timestamp",
            headers=headers,
        )
        assert r422.status_code == 422
    finally:
        test_app.dependency_overrides.clear()


async def test_arena_benchmarks_endpoint_auth_and_response(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /api/v1/arena/benchmarks enforces auth and returns aggregated response."""
    doc_id = uuid4()
    unauth = await async_client.get(f"/api/v1/arena/benchmarks?document_id={doc_id}")
    assert unauth.status_code == 401

    stub_response = ArenaBenchmarksResponse(
        document_id=doc_id,
        total_runs=3,
        judged_runs=2,
        total_cost_usd=0.0012,
        mode_counts=ArenaModeCounts(
            model_comparison=2,
            strategy_comparison=1,
            ablation=0,
        ),
        models=[
            BenchmarkBucket(
                label="gemini-3.5-flash-lite",
                trials=2,
                wins=1,
                ties=1,
                losses=0,
                avg_ttft_ms=110.5,
                avg_total_ms=340.0,
                avg_faithfulness=0.95,
                avg_relevancy=0.9,
                total_cost_usd=0.0004,
            )
        ],
        strategies=[
            BenchmarkBucket(
                label="parent_child",
                trials=1,
                wins=1,
                ties=0,
                losses=0,
                avg_ttft_ms=120.0,
                avg_total_ms=360.0,
                avg_faithfulness=0.92,
                avg_relevancy=0.88,
                total_cost_usd=0.0002,
            )
        ],
    )

    seen_filters: list[str] = []

    async def _fake_query(
        _db: AsyncSession,
        *,
        document_id: UUID,
        session_id: str,
        instructions_filter: str = "all",
    ) -> ArenaBenchmarksResponse:
        assert document_id == doc_id
        assert session_id == "sess-bench"
        seen_filters.append(instructions_filter)
        return stub_response.model_copy(update={"baseline_runs": 2, "prompted_runs": 1})

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield object()  # type: ignore[misc]

    monkeypatch.setattr("chunk_me.api.v1.arena.query_arena_benchmarks", _fake_query)
    test_app.dependency_overrides[get_db_session] = _override_db
    try:
        token, _ = create_access_token(test_settings, role="demo", session_id="sess-bench")
        resp = await async_client.get(
            f"/api/v1/arena/benchmarks?document_id={doc_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total_runs"] == 3
        assert body["judged_runs"] == 2
        assert body["baseline_runs"] == 2
        assert body["prompted_runs"] == 1
        assert body["mode_counts"]["model_comparison"] == 2
        assert body["models"][0]["label"] == "gemini-3.5-flash-lite"
        assert body["strategies"][0]["label"] == "parent_child"

        r_base = await async_client.get(
            f"/api/v1/arena/benchmarks?document_id={doc_id}&instructions_filter=baseline",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_base.status_code == 200
        r_prompted = await async_client.get(
            f"/api/v1/arena/benchmarks?document_id={doc_id}&instructions_filter=prompted",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_prompted.status_code == 200
        r_bad = await async_client.get(
            f"/api/v1/arena/benchmarks?document_id={doc_id}&instructions_filter=invalid",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r_bad.status_code == 422
        assert seen_filters == ["all", "baseline", "prompted"]
    finally:
        test_app.dependency_overrides.clear()
