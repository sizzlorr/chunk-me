"""Unit tests for Arena single-side retry, rerank_pool_size forwarding, and eval parity."""

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.api.v1.arena import get_arena_service
from chunk_me.core.database import get_db_session
from chunk_me.db.models import ArenaRun
from chunk_me.schemas.arena import (
    ArenaRetrySideRequest,
    ArenaStreamRequest,
    SidePipelineConfig,
)
from chunk_me.services.arena import ArenaRunNotFoundError, ArenaService
from chunk_me.services.evaluator import ArenaEvaluator
from tests.unit.arena_fixtures import (
    FakeRetrievalService,
    FakeStreamingProvider,
    make_arena_run,
    make_recording_session_factory,
    parse_sse_frames,
    sample_retrieval_response,
)
from tests.unit.evaluator_fixtures import StubJudgeProvider, judge_payload


async def test_arena_retry_side_service_and_http_endpoint(
    test_app: FastAPI,
    async_client: AsyncClient,
    auth_headers: Any,
) -> None:
    """Retry-side reuses stored retrieval context, updates only target side, and streams SSE."""
    doc_id = uuid4()
    idx_a = uuid4()
    run_id = uuid4()
    stored_run = make_arena_run(
        run_id=run_id,
        session_id="sess-retry",
        document_id=doc_id,
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="deepseek/deepseek-v4.1-flash",
        retrieval_a=sample_retrieval_response(doc_id, idx_a, "markdown").model_dump(
            mode="json", exclude={"document_id", "index_id", "query"}
        ),
        response_a="Healthy side A answer [1].",
        response_b="",
        metrics_a={
            "side": "a",
            "model": "gemini-3.5-flash-lite",
            "ttft_ms": 40.0,
            "total_ms": 120.0,
            "input_tokens": 50,
            "output_tokens": 12,
            "cost_usd": 0.00001,
            "error": None,
        },
        metrics_b={
            "side": "b",
            "model": "deepseek/deepseek-v4.1-flash",
            "ttft_ms": None,
            "total_ms": 50.0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
            "error": "Error code: 403",
        },
    )

    service = ArenaService(
        session_factory=make_recording_session_factory(existing_run=stored_run),
        retrieval_service=FakeRetrievalService({}),  # type: ignore[arg-type]
        providers={
            "openrouter": FakeStreamingProvider(
                {"deepseek/deepseek-v4.1-flash": ["Recovered ", "Side B [1]."]}
            )
        },
    )
    parsed = parse_sse_frames(
        "".join(
            [
                frame
                async for frame in service.stream_retry_side(
                    run_id=run_id,
                    request=ArenaRetrySideRequest(side="b"),
                    session_id="sess-retry",
                )
            ]
        )
    )
    assert [n for n, _ in parsed] == ["delta", "delta", "metrics", "done"]
    assert stored_run.response_a == "Healthy side A answer [1]."
    assert stored_run.response_b == "Recovered Side B [1]."
    assert stored_run.metrics_b["error"] is None
    assert stored_run.metrics_b["output_tokens"] == 20

    headers = auth_headers(role="demo", session_id="sess-retry")
    unauth = await async_client.post(f"/api/v1/arena/runs/{run_id}/retry-side", json={"side": "b"})
    assert unauth.status_code == 401

    class _StubRetryArenaService:
        def __init__(self, *, missing: bool = False) -> None:
            self._missing = missing

        async def load_accessible_run(
            self, _db: AsyncSession, *, run_id: UUID, session_id: str
        ) -> ArenaRun:
            _ = (run_id, session_id)
            if self._missing:
                raise ArenaRunNotFoundError("not found")
            return stored_run

        async def stream_retry_side(
            self, *, run_id: UUID, request: ArenaRetrySideRequest, session_id: str
        ) -> AsyncIterator[str]:
            _ = (request, session_id)
            yield 'event: delta\ndata: {"side":"b","text":"ok"}\n\n'
            yield f'event: done\ndata: {{"run_id":"{run_id}","side":"b"}}\n\n'

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield None  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    try:
        test_app.dependency_overrides[get_arena_service] = lambda: _StubRetryArenaService(
            missing=True
        )
        assert (
            await async_client.post(
                f"/api/v1/arena/runs/{run_id}/retry-side", headers=headers, json={"side": "b"}
            )
        ).status_code == 404

        test_app.dependency_overrides[get_arena_service] = lambda: _StubRetryArenaService()
        r200 = await async_client.post(
            f"/api/v1/arena/runs/{run_id}/retry-side", headers=headers, json={"side": "b"}
        )
        assert r200.status_code == 200
        assert r200.headers["content-type"].startswith("text/event-stream")
        assert [name for name, _ in parse_sse_frames(r200.text)] == ["delta", "done"]
    finally:
        test_app.dependency_overrides.clear()


async def test_arena_forwards_rerank_pool_size_and_preserves_retry_retrieval_fields() -> None:
    """Arena forwards rerank_pool_size and retry_side preserves stored retrieval config fields."""
    doc_id = uuid4()
    idx_a = uuid4()
    retrieval = FakeRetrievalService(
        default_response=sample_retrieval_response(doc_id, idx_a, "recursive")
    )
    service = ArenaService(
        session_factory=make_recording_session_factory([]),
        retrieval_service=retrieval,  # type: ignore[arg-type]
        providers={"gemini": FakeStreamingProvider(default_script=["Retry answer [1]."])},
    )
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="What is RRF?",
        index_a_id=idx_a,
        index_b_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        config_a=SidePipelineConfig(rerank_pool_size=42),
        config_b=SidePipelineConfig(rerank_pool_size=15),
        run_eval=False,
    )
    _ = [frame async for frame in service.stream_run(req, session_id="sess-pool")]
    assert sorted(c["rerank_pool_size"] for c in retrieval.call_kwargs) == [15, 42]

    run_preserve = make_arena_run(
        session_id="sess-retry",
        document_id=doc_id,
        index_a_id=idx_a,
        model_b="gemini-3.5-flash-lite",
        config_b=SidePipelineConfig(
            retrieval_mode="sparse_only",
            top_k=9,
            use_reranker=False,
            fts_mode="strict_only",
            rerank_pool_size=45,
            temperature=0.2,
            strict_citations=True,
        ).model_dump(mode="json"),
    )
    retry_service = ArenaService(
        session_factory=make_recording_session_factory(existing_run=run_preserve),
        retrieval_service=retrieval,  # type: ignore[arg-type]
        providers={"gemini": FakeStreamingProvider(default_script=["Retry answer [1]."])},
    )
    _ = [
        f
        async for f in retry_service.stream_retry_side(
            run_id=run_preserve.id,
            request=ArenaRetrySideRequest(
                side="b",
                run_eval=False,
                temperature=0.9,
                config=SidePipelineConfig(
                    retrieval_mode="dense_only",
                    top_k=3,
                    use_reranker=True,
                    fts_mode="always_or",
                    rerank_pool_size=10,
                    temperature=0.4,
                    max_tokens=1024,
                    strict_citations=False,
                    include_metadata_headers=False,
                ),
            ),
            session_id="sess-retry",
        )
    ]
    assert run_preserve.config_b is not None
    assert run_preserve.config_b["retrieval_mode"] == "sparse_only"
    assert run_preserve.config_b["top_k"] == 9
    assert run_preserve.config_b["use_reranker"] is False
    assert run_preserve.config_b["fts_mode"] == "strict_only"
    assert run_preserve.config_b["rerank_pool_size"] == 45
    assert run_preserve.config_b["temperature"] == 0.9
    assert run_preserve.config_b["max_tokens"] == 1024
    assert run_preserve.config_b["strict_citations"] is False
    assert run_preserve.config_b["include_metadata_headers"] is False


@pytest.mark.parametrize(
    ("eval_result", "error_b", "req_run_eval", "expect_eval", "expect_calls"),
    [
        ({"winner": "a", "reasoning": "old"}, None, False, False, 0),
        (None, None, None, False, 0),
        (None, "429 rate limit", None, True, 2),
        (None, None, True, True, 2),
    ],
)
async def test_arena_retry_side_run_eval_parity(
    eval_result: dict[str, Any] | None,
    error_b: str | None,
    req_run_eval: bool | None,
    expect_eval: bool,
    expect_calls: int,
) -> None:
    """stream_retry_side honors explicit run_eval and recovery defaults."""
    doc_id = uuid4()
    idx_a = uuid4()
    run_row = make_arena_run(
        session_id="sess-retry",
        document_id=doc_id,
        index_a_id=idx_a,
        model_b="gemini-3.5-flash-lite",
        metrics_b={
            "side": "b",
            "model": "gemini-3.5-flash-lite",
            "ttft_ms": None if error_b else 50.0,
            "total_ms": 120.0,
            "input_tokens": 0 if error_b else 40,
            "output_tokens": 0 if error_b else 12,
            "cost_usd": 0.0,
            "error": error_b,
        },
        eval_result=eval_result,
    )
    judge = StubJudgeProvider(payload=judge_payload(faithfulness=0.95, answer_relevancy=0.92))
    service = ArenaService(
        session_factory=make_recording_session_factory(existing_run=run_row),
        retrieval_service=FakeRetrievalService(
            default_response=sample_retrieval_response(doc_id, idx_a, "recursive")
        ),  # type: ignore[arg-type]
        providers={"gemini": FakeStreamingProvider(default_script=["Retry answer [1]."])},
        evaluator=ArenaEvaluator(llm_provider=judge),
    )
    frames = parse_sse_frames(
        "".join(
            [
                f
                async for f in service.stream_retry_side(
                    run_id=run_row.id,
                    request=ArenaRetrySideRequest(side="b", run_eval=req_run_eval),
                    session_id="sess-retry",
                )
            ]
        )
    )
    assert ("eval_result" in [name for name, _ in frames]) is expect_eval
    assert (run_row.eval_result is not None) is expect_eval
    assert judge.calls == expect_calls
