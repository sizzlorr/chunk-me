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

    retrieve_resp = await async_client.post(
        f"/api/v1/documents/{uuid4()}/retrieve",
        headers=headers,
        json={"query": "test budget", "index_id": str(uuid4())},
    )
    assert retrieve_resp.status_code == 503
    assert "budget cap" in retrieve_resp.json()["detail"].lower()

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


async def test_daily_budget_fail_closed_in_production_and_protects_retrieve(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
    fake_redis: FakeRedis,
) -> None:
    """Production budget tracker fails closed on Redis errors and retrieve checks budget."""
    from chunk_me.api.v1.retrieval import get_retrieval_service
    from chunk_me.core.security import get_app_settings

    # 1. Fail-closed tracker blocks when Redis is unavailable.
    unhealthy_redis = FakeRedis(healthy=False)
    strict_tracker = DailyBudgetTracker(
        cast(Redis, unhealthy_redis),
        daily_cap_usd=1.0,
        fail_closed=True,
    )
    status_outage = await strict_tracker.get_status()
    assert status_outage.allowed is False
    assert status_outage.unavailable is True

    reserve_outage = await strict_tracker.reserve(0.01)
    assert reserve_outage.allowed is False
    assert reserve_outage.unavailable is True

    # 2. Production require_daily_budget returns 503 when Redis is down.
    from fastapi import HTTPException
    from starlette.requests import Request

    from chunk_me.core.budget import require_daily_budget

    prod_settings = test_settings.model_copy(
        update={
            "app_env": "production",
            "gemini_api_key": test_settings.jwt_secret_key,
        }
    )
    test_app.state.budget_tracker = strict_tracker
    req_scope = {"type": "http", "method": "POST", "path": "/", "headers": [], "app": test_app}
    with pytest.raises(HTTPException) as exc_info:
        await require_daily_budget(
            Request(req_scope),
            redis_client=cast(Redis, unhealthy_redis),
            settings=prod_settings,
        )
    assert exc_info.value.status_code == 503
    assert "unavailable" in str(exc_info.value.detail).lower()

    test_app.dependency_overrides[get_app_settings] = lambda: prod_settings

    async def _fake_db() -> AsyncIterator[object]:
        yield object()

    test_app.dependency_overrides[get_db_session] = _fake_db
    test_app.dependency_overrides[get_retrieval_service] = lambda: object()

    token, _ = create_access_token(prod_settings, role="demo", session_id="sess-prod-budget")

    try:
        # Keep app-level fake_redis healthy so rate limiting passes and execution
        # reaches require_daily_budget (backed by strict_tracker / unhealthy_redis).
        resp = await async_client.post(
            f"/api/v1/documents/{uuid4()}/retrieve",
            headers={"Authorization": f"Bearer {token}"},
            json={"query": "test", "index_id": str(uuid4())},
        )
        assert resp.status_code == 503
        assert resp.headers.get("Retry-After") == "5"
        assert "budget" in resp.json()["detail"].lower()
    finally:
        test_app.dependency_overrides.clear()


async def test_profiler_and_query_generator_record_llm_spend(
    fake_redis: FakeRedis,
    test_settings: Settings,
) -> None:
    """ProfilerAgent and QueryGeneratorService record LLM spend in DailyBudgetTracker."""
    from langgraph.checkpoint.memory import MemorySaver
    from pydantic import BaseModel

    from chunk_me.agents.profiler import ProfilerAgent
    from chunk_me.services.llm.base import LLMResult
    from chunk_me.services.query_generator import QueryGeneratorService

    tracker = DailyBudgetTracker(cast(Redis, fake_redis), daily_cap_usd=5.0)
    date_key = tracker.key_for_date()

    class _MeteredProfilerLLM:
        async def generate_structured[T: BaseModel](
            self,
            *,
            prompt: str,
            system_prompt: str,
            response_model: type[T],
            model: str | None = None,
            temperature: float = 0.0,
        ) -> LLMResult[T]:
            _ = (prompt, system_prompt, model, temperature)
            parsed = response_model.model_validate(
                {
                    "strategy": "recursive",
                    "reasoning": "Metered test.",
                    "confidence": 0.85,
                    "chunk_size": 512,
                    "chunk_overlap": 64,
                }
            )
            return LLMResult(
                parsed=parsed,
                raw_text="{}",
                model="gemini-3.5-flash-lite",
                input_tokens=100_000,
                output_tokens=50_000,
            )

    @asynccontextmanager
    async def _fake_session_factory() -> AsyncIterator[object]:
        yield object()

    profiler = ProfilerAgent(
        session_factory=_fake_session_factory,  # type: ignore[arg-type]
        indexing_service=cast(Any, object()),
        llm_provider=_MeteredProfilerLLM(),
        checkpointer=MemorySaver(),
        budget_tracker=tracker,
    )
    await profiler.start_profile(
        document_id=uuid4(),
        filename="guide.md",
        content_type="text/markdown",
        page_count=1,
        raw_text="# Guide\n\nSome content.",
    )
    spend_after_profiler = float(fake_redis.kv[date_key])
    assert spend_after_profiler > 0.0

    class _MeteredQueryLLM:
        async def generate_structured[T: BaseModel](
            self,
            *,
            prompt: str,
            system_prompt: str,
            response_model: type[T],
            model: str | None = None,
            temperature: float = 0.0,
        ) -> LLMResult[T]:
            _ = (prompt, system_prompt, model, temperature)
            parsed = response_model.model_validate(
                {
                    "questions": [
                        {
                            "question": "What is the main topic covered in the guide?",
                            "category": "fact_lookup",
                            "rationale": "Checks basic retrieval.",
                        }
                    ]
                }
            )
            return LLMResult(
                parsed=parsed,
                raw_text="{}",
                model="gemini-3.5-flash-lite",
                input_tokens=100_000,
                output_tokens=50_000,
            )

    qgen = QueryGeneratorService(
        settings=test_settings,
        gemini_provider=_MeteredQueryLLM(),
        redis_client=cast(Redis, fake_redis),
        budget_tracker=tracker,
    )
    await qgen.suggest_questions(
        document_id=uuid4(),
        filename="guide.md",
        sha256="a" * 64,
        raw_text="# Guide\n\nSome content.",
    )
    assert float(fake_redis.kv[date_key]) > spend_after_profiler
