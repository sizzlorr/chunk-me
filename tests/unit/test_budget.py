"""Unit tests for Redis daily global AI budget tracking and HTTP circuit-breaker."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis

from chunk_me.api.v1.arena import get_arena_service
from chunk_me.api.v1.documents import get_profiler_agent
from chunk_me.core.budget import DailyBudgetTracker
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.security import create_access_token
from chunk_me.schemas.arena import ArenaStreamRequest
from chunk_me.schemas.retrieval import RetrievalTelemetry, RetrievedChunk, RetrieveResponse
from chunk_me.services.arena import ArenaService
from chunk_me.services.embeddings import EmbeddingServiceError, GeminiEmbeddingService
from chunk_me.services.llm.base import LLMStreamEvent
from tests.conftest import FakeRedis


async def test_daily_budget_tracker_accumulates_sets_ttl_and_blocks_at_cap(
    fake_redis: FakeRedis,
) -> None:
    tracker = DailyBudgetTracker(cast(Redis, fake_redis), daily_cap_usd=0.05)
    fixed_now = datetime(2026, 12, 11, 14, 30, tzinfo=UTC)
    expected_key = "budget:daily:2026-12-11"

    initial = await tracker.get_status(now=fixed_now)
    assert initial.allowed is True
    assert initial.spent_usd == 0.0
    assert initial.remaining_usd == pytest.approx(0.05)

    total = await tracker.record_spend(0.02, now=fixed_now)
    assert total == pytest.approx(0.02)
    assert fake_redis.kv_ttls[expected_key] == 60 * 60 * 48

    mid = await tracker.get_status(now=fixed_now)
    assert mid.allowed is True
    assert mid.spent_usd == pytest.approx(0.02)
    assert mid.remaining_usd == pytest.approx(0.03)

    await tracker.record_spend(0.03, now=fixed_now)
    capped = await tracker.get_status(now=fixed_now)
    assert capped.allowed is False
    assert capped.spent_usd == pytest.approx(0.05)
    assert capped.remaining_usd == 0.0


async def test_daily_budget_tracker_zero_cap_and_redis_failure_fail_open(
    fake_redis: FakeRedis,
) -> None:
    unlimited = DailyBudgetTracker(cast(Redis, fake_redis), daily_cap_usd=0.0)
    await unlimited.record_spend(10.0)
    status_unlimited = await unlimited.get_status()
    assert status_unlimited.allowed is True

    fake_redis.healthy = False
    resilient = DailyBudgetTracker(cast(Redis, fake_redis), daily_cap_usd=1.0)
    assert await resilient.record_spend(0.5) == 0.0
    status_outage = await resilient.get_status()
    assert status_outage.allowed is True


async def test_budget_circuit_breaker_blocks_arena_and_upload_with_503(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
    fake_redis: FakeRedis,
) -> None:
    async def _fake_db() -> AsyncIterator[object]:
        yield object()

    test_app.dependency_overrides[get_db_session] = _fake_db
    test_app.dependency_overrides[get_arena_service] = lambda: object()
    test_app.dependency_overrides[get_profiler_agent] = lambda: object()

    tracker = DailyBudgetTracker(
        cast(Redis, fake_redis),
        daily_cap_usd=test_settings.daily_budget_usd_cap,
    )
    test_app.state.budget_tracker = tracker
    await tracker.record_spend(test_settings.daily_budget_usd_cap)

    token, _ = create_access_token(role="demo", session_id="sess-budget", settings=test_settings)
    headers = {"Authorization": f"Bearer {token}"}

    arena_resp = await async_client.post(
        "/api/v1/arena/stream",
        headers=headers,
        json={
            "mode": "model_comparison",
            "document_id": str(uuid4()),
            "index_a_id": str(uuid4()),
            "model_a": "gemini-3.5-flash-lite",
            "model_b": "gemini-3.5-flash",
            "query": "Test budget block",
        },
    )
    assert arena_resp.status_code == 503
    assert "Retry-After" in arena_resp.headers
    assert arena_resp.headers["X-Budget-Cap-USD"] == f"{test_settings.daily_budget_usd_cap:.4f}"
    assert "budget cap" in arena_resp.json()["detail"].lower()

    upload_resp = await async_client.post(
        "/api/v1/documents/upload",
        headers=headers,
        files={"file": ("notes.md", b"# Hello", "text/markdown")},
    )
    assert upload_resp.status_code == 503

    health_resp = await async_client.get("/api/v1/health")
    assert health_resp.status_code == 200


async def test_daily_budget_reserve_and_reconcile_lifecycle(fake_redis: FakeRedis) -> None:
    tracker = DailyBudgetTracker(cast(Redis, fake_redis), daily_cap_usd=0.05)
    fixed_now = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)

    res1 = await tracker.reserve(0.03, now=fixed_now)
    assert res1.allowed is True
    assert res1.reserved_usd == pytest.approx(0.03)
    assert res1.spent_usd == pytest.approx(0.03)

    # Concurrent second request still under cap is allowed, pushing provisional spend >= cap.
    res2 = await tracker.reserve(0.03, now=fixed_now)
    assert res2.allowed is True
    assert res2.spent_usd == pytest.approx(0.06)

    # Third request sees provisional spend >= cap and is rejected before calling upstream LLM.
    res3 = await tracker.reserve(0.01, now=fixed_now)
    assert res3.allowed is False
    assert res3.reserved_usd == 0.0

    # Reconciling res1 to lower actual cost restores headroom, and res2 failure releases hold.
    after_res1 = await tracker.reconcile(res1, actual_usd=0.01)
    assert after_res1 == pytest.approx(0.04)

    after_res2_fail = await tracker.reconcile(res2, actual_usd=0.0)
    assert after_res2_fail == pytest.approx(0.01)

    # Clamps at 0.0 even if reconciling more negative delta.
    assert await tracker.reconcile(res1, actual_usd=0.0) == 0.0


async def test_arena_and_embeddings_reserve_and_release_budget_on_failure(
    fake_redis: FakeRedis,
    test_settings: Settings,
) -> None:
    tracker = DailyBudgetTracker(cast(Redis, fake_redis), daily_cap_usd=0.05)
    fixed_date_key = tracker.key_for_date()

    # 1. Embeddings: failed batch releases its pre-hold back to 0.0.
    async def _failing_embed(_texts: Any, _task_type: Any) -> list[list[float]]:
        assert float(fake_redis.kv[fixed_date_key]) > 0.0
        raise RuntimeError("Gemini outage")

    emb_service = GeminiEmbeddingService(
        test_settings,
        redis_client=cast(Redis, fake_redis),
        batch_embed_fn=_failing_embed,
        budget_tracker=tracker,
        max_retries=1,
    )
    with pytest.raises(RuntimeError, match="Gemini outage"):
        await emb_service.embed_texts(["hello world " * 50])
    assert float(fake_redis.kv[fixed_date_key]) == pytest.approx(0.0)

    # 2. Embeddings: exhausted budget blocks batch before calling provider.
    await tracker.record_spend(0.05)
    with pytest.raises(EmbeddingServiceError, match="budget cap"):
        await emb_service.embed_texts(["blocked batch"])

    # 3. Arena: reset spend, then simulate failing provider releasing pre-hold.
    fake_redis.kv[fixed_date_key] = "0.0"
    doc_id = uuid4()
    idx_a = uuid4()
    chunk_id = uuid4()
    retrieval_resp = RetrieveResponse(
        document_id=doc_id,
        index_id=idx_a,
        query="Test",
        chunks=[
            RetrievedChunk(
                chunk_id=chunk_id,
                source_chunk_id=chunk_id,
                chunk_level="standard",
                chunk_index=0,
                content="Evidence passage.",
                token_count=4,
                page_number=1,
                section_path="Intro",
                dense_score=0.9,
                sparse_score=0.5,
                rrf_score=0.03,
                rerank_score=0.9,
                raw_rank=1,
                final_rank=1,
            )
        ],
        telemetry=RetrievalTelemetry(
            embed_ms=1.0,
            db_search_ms=1.0,
            rerank_ms=1.0,
            total_ms=3.0,
            dense_candidates=1,
            sparse_candidates=1,
            fused_candidates=1,
            hydrated_candidates=1,
            reranker_enabled=True,
            strategy="recursive",
        ),
    )

    class _StubRetrieval:
        async def retrieve(self, *_args: Any, **_kwargs: Any) -> RetrieveResponse:
            return retrieval_resp

    class _FailingProvider:
        async def stream(self, **kwargs: Any) -> AsyncIterator[LLMStreamEvent]:
            if not kwargs:
                yield LLMStreamEvent()
            raise RuntimeError("Upstream 500")

    class _NoopSession:
        def add(self, _obj: Any) -> None:
            return None

        async def commit(self) -> None:
            return None

    @asynccontextmanager
    async def _session_factory() -> AsyncIterator[Any]:
        yield _NoopSession()

    arena = ArenaService(
        session_factory=_session_factory,  # type: ignore[arg-type]
        retrieval_service=_StubRetrieval(),  # type: ignore[arg-type]
        providers={"gemini": _FailingProvider()},
        budget_tracker=tracker,
    )
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="Test",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash",
    )
    frames = [frame async for frame in arena.stream_run(req, session_id="sess-budget-arena")]
    assert any("Upstream 500" in f for f in frames)
    assert float(fake_redis.kv[fixed_date_key]) == pytest.approx(0.0)

    # 4. Arena: exhausted budget blocks provider calls with side-scoped error event.
    await tracker.record_spend(0.05)
    frames_blocked = [
        frame async for frame in arena.stream_run(req, session_id="sess-budget-arena-2")
    ]
    assert any("Daily global AI budget cap reached" in f for f in frames_blocked)
