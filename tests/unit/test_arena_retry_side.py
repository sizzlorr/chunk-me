"""Unit tests for Arena single-side retry, rerank_pool_size forwarding, and eval parity."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.api.v1.arena import get_arena_service
from chunk_me.core.config import Settings
from chunk_me.core.database import get_db_session
from chunk_me.core.security import create_access_token
from chunk_me.db.models import ArenaRun
from chunk_me.schemas.arena import (
    ArenaRetrySideRequest,
    ArenaStreamRequest,
    SidePipelineConfig,
)
from chunk_me.schemas.retrieval import RetrieveResponse
from chunk_me.services.arena import ArenaRunNotFoundError, ArenaService
from chunk_me.services.evaluator import ArenaEvaluator
from chunk_me.services.llm.base import LLMResult, LLMStreamEvent
from tests.unit.arena_fixtures import (
    FakeRetrievalService,
    FakeStreamingProvider,
    make_recording_session_factory,
    parse_sse_frames,
    sample_retrieval_response,
)


async def test_arena_retry_side_service_and_http_endpoint(
    test_app: FastAPI,
    async_client: AsyncClient,
    test_settings: Settings,
) -> None:
    """Retry-side reuses stored retrieval context, updates only target side, and streams SSE."""
    doc_id = uuid4()
    idx_a = uuid4()
    run_id = uuid4()

    stored_run = ArenaRun(
        id=run_id,
        session_id="sess-retry",
        document_id=doc_id,
        mode="model_comparison",
        query="What is RRF?",
        index_a_id=idx_a,
        index_b_id=None,
        model_a="gemini-3.5-flash-lite",
        model_b="deepseek/deepseek-v4.1-flash",
        retrieval_a=sample_retrieval_response(doc_id, idx_a, "markdown").model_dump(
            mode="json", exclude={"document_id", "index_id", "query"}
        ),
        retrieval_b=None,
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
        eval_result=None,
        created_at=datetime.now(tz=UTC),
    )

    class _RunSession:
        async def scalar(self, _stmt: Any) -> ArenaRun | None:
            return stored_run

        async def commit(self) -> None:
            return None

    def _make_run_session_factory() -> Any:
        @asynccontextmanager
        async def _ctx() -> AsyncIterator[Any]:
            yield _RunSession()

        return _ctx

    openrouter_stub = FakeStreamingProvider(
        {"deepseek/deepseek-v4.1-flash": ["Recovered ", "Side B [1]."]}
    )
    service = ArenaService(
        session_factory=_make_run_session_factory(),
        retrieval_service=FakeRetrievalService({}),  # type: ignore[arg-type]
        providers={"openrouter": openrouter_stub},
    )

    raw_frames = [
        frame
        async for frame in service.stream_retry_side(
            run_id=run_id,
            request=ArenaRetrySideRequest(side="b"),
            session_id="sess-retry",
        )
    ]
    parsed = parse_sse_frames("".join(raw_frames))
    assert [n for n, _ in parsed] == ["delta", "delta", "metrics", "done"]
    assert stored_run.response_a == "Healthy side A answer [1]."
    assert stored_run.response_b == "Recovered Side B [1]."
    assert stored_run.metrics_b["error"] is None
    assert stored_run.metrics_b["output_tokens"] == 20

    # HTTP endpoint checks
    token, _ = create_access_token(test_settings, role="demo", session_id="sess-retry")
    headers = {"Authorization": f"Bearer {token}"}

    unauth = await async_client.post(f"/api/v1/arena/runs/{run_id}/retry-side", json={"side": "b"})
    assert unauth.status_code == 401

    class _StubRetryArenaService:
        def __init__(self, *, missing: bool = False) -> None:
            self._missing = missing

        async def load_accessible_run(
            self,
            _db: AsyncSession,
            *,
            run_id: UUID,
            session_id: str,
        ) -> ArenaRun:
            _ = (run_id, session_id)
            if self._missing:
                raise ArenaRunNotFoundError("not found")
            return stored_run

        async def stream_retry_side(
            self,
            *,
            run_id: UUID,
            request: ArenaRetrySideRequest,
            session_id: str,
        ) -> AsyncIterator[str]:
            _ = (request, session_id)
            yield 'event: delta\ndata: {"side":"b","text":"ok"}\n\n'
            yield f'event: done\ndata: {{"run_id":"{run_id}","side":"b"}}\n\n'

    async def _override_db() -> AsyncIterator[AsyncSession]:
        yield _RunSession()  # type: ignore[misc]

    test_app.dependency_overrides[get_db_session] = _override_db
    try:
        test_app.dependency_overrides[get_arena_service] = lambda: _StubRetryArenaService(
            missing=True
        )
        r404 = await async_client.post(
            f"/api/v1/arena/runs/{run_id}/retry-side",
            headers=headers,
            json={"side": "b"},
        )
        assert r404.status_code == 404

        test_app.dependency_overrides[get_arena_service] = lambda: _StubRetryArenaService()
        r200 = await async_client.post(
            f"/api/v1/arena/runs/{run_id}/retry-side",
            headers=headers,
            json={"side": "b"},
        )
        assert r200.status_code == 200
        assert r200.headers["content-type"].startswith("text/event-stream")
        http_frames = parse_sse_frames(r200.text)
        assert [name for name, _ in http_frames] == ["delta", "done"]
    finally:
        test_app.dependency_overrides.clear()


async def test_arena_forwards_rerank_pool_size_and_retry_side_run_eval_parity() -> None:
    """Arena forwards rerank_pool_size and stream_retry_side honors run_eval parity."""
    doc_id = uuid4()
    idx_a = uuid4()
    seen_rerank_pool_sizes: list[int | None] = []

    class _PoolSpyRetrieval:
        async def ensure_index_ready(self, *_args: Any, **_kwargs: Any) -> None:
            return None

        async def retrieve(self, *_args: Any, **kwargs: Any) -> RetrieveResponse:
            raw_pool = kwargs.get("rerank_pool_size")
            seen_rerank_pool_sizes.append(raw_pool if isinstance(raw_pool, int) else None)
            return sample_retrieval_response(doc_id, idx_a, "recursive")

    class _StreamingProvider:
        async def stream(self, **_kwargs: Any) -> AsyncIterator[LLMStreamEvent]:
            yield LLMStreamEvent(delta="Retry answer [1].")
            yield LLMStreamEvent(
                is_final=True, input_tokens=20, output_tokens=5, finish_reason="stop"
            )

    class _CountingJudge:
        def __init__(self) -> None:
            self.calls = 0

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
            self.calls += 1
            parsed = response_model.model_validate(
                {
                    "abstention": "none",
                    "unsupported_claims": [],
                    "missing_details": [],
                    "notes": "Grounded",
                    "faithfulness": 0.95,
                    "answer_relevancy": 0.92,
                    "citation_accuracy": 1.0,
                }
            )
            return LLMResult(
                parsed=parsed,
                raw_text="{}",
                model="gemini-3.5-flash-lite",
                input_tokens=10,
                output_tokens=10,
            )

    saved_runs: list[ArenaRun] = []
    judge_stub = _CountingJudge()
    service = ArenaService(
        session_factory=make_recording_session_factory(saved_runs),
        retrieval_service=_PoolSpyRetrieval(),  # type: ignore[arg-type]
        providers={"gemini": _StreamingProvider()},
        evaluator=ArenaEvaluator(llm_provider=judge_stub),
    )

    # 1. Verify rerank_pool_size forwards to HybridRetrievalService.retrieve()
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
    assert seen_rerank_pool_sizes == [42, 15]
    assert judge_stub.calls == 0

    def _make_stored_run(
        *,
        eval_result: dict[str, Any] | None,
        error_b: str | None = None,
    ) -> ArenaRun:
        return ArenaRun(
            id=uuid4(),
            session_id="sess-retry",
            document_id=doc_id,
            mode="model_comparison",
            query="What is RRF?",
            index_a_id=idx_a,
            index_b_id=None,
            model_a="gemini-3.5-flash-lite",
            model_b="gemini-3.5-flash-lite",
            retrieval_a=sample_retrieval_response(doc_id, idx_a, "recursive").model_dump(
                mode="json", exclude={"document_id", "index_id", "query"}
            ),
            retrieval_b=None,
            response_a="Side A [1].",
            response_b="" if error_b else "Side B [1].",
            metrics_a={
                "side": "a",
                "model": "gemini-3.5-flash-lite",
                "ttft_ms": 20.0,
                "total_ms": 50.0,
                "input_tokens": 20,
                "output_tokens": 5,
                "cost_usd": 0.0,
                "error": None,
            },
            metrics_b={
                "side": "b",
                "model": "gemini-3.5-flash-lite",
                "ttft_ms": None if error_b else 20.0,
                "total_ms": 50.0,
                "input_tokens": 0 if error_b else 20,
                "output_tokens": 0 if error_b else 5,
                "cost_usd": 0.0,
                "error": error_b,
            },
            eval_result=eval_result,
            created_at=datetime.now(tz=UTC),
        )

    def _make_retry_service(run_row: ArenaRun) -> ArenaService:
        class _RunSession:
            async def scalar(self, _stmt: Any) -> ArenaRun:
                return run_row

            async def commit(self) -> None:
                return None

        @asynccontextmanager
        async def _ctx() -> AsyncIterator[Any]:
            yield _RunSession()

        return ArenaService(
            session_factory=_ctx,  # type: ignore[arg-type]
            retrieval_service=_PoolSpyRetrieval(),  # type: ignore[arg-type]
            providers={"gemini": _StreamingProvider()},
            evaluator=ArenaEvaluator(llm_provider=judge_stub),
        )

    # 2. run_eval=False skips judge and clears stale eval_result
    stale_eval = {"winner": "a", "reasoning": "old"}
    run_clear = _make_stored_run(eval_result=stale_eval)
    frames_no_eval = parse_sse_frames(
        "".join(
            [
                f
                async for f in _make_retry_service(run_clear).stream_retry_side(
                    run_id=run_clear.id,
                    request=ArenaRetrySideRequest(side="b", run_eval=False),
                    session_id="sess-retry",
                )
            ]
        )
    )
    assert "eval_result" not in [name for name, _ in frames_no_eval]
    assert run_clear.eval_result is None
    assert judge_stub.calls == 0

    # 3. Omitted run_eval skips judge when original run succeeded without eval
    run_unjudged_ok = _make_stored_run(eval_result=None, error_b=None)
    frames_omitted_skip = parse_sse_frames(
        "".join(
            [
                f
                async for f in _make_retry_service(run_unjudged_ok).stream_retry_side(
                    run_id=run_unjudged_ok.id,
                    request=ArenaRetrySideRequest(side="b"),
                    session_id="sess-retry",
                )
            ]
        )
    )
    assert "eval_result" not in [name for name, _ in frames_omitted_skip]
    assert judge_stub.calls == 0

    # 4. Omitted run_eval runs judge when recovering a failed side
    run_failed_b = _make_stored_run(eval_result=None, error_b="429 rate limit")
    frames_recover_eval = parse_sse_frames(
        "".join(
            [
                f
                async for f in _make_retry_service(run_failed_b).stream_retry_side(
                    run_id=run_failed_b.id,
                    request=ArenaRetrySideRequest(side="b"),
                    session_id="sess-retry",
                )
            ]
        )
    )
    assert "eval_result" in [name for name, _ in frames_recover_eval]
    assert run_failed_b.eval_result is not None
    assert judge_stub.calls == 2

    # 5. Explicit run_eval=True runs judge even on previously unjudged healthy run
    run_explicit_eval = _make_stored_run(eval_result=None, error_b=None)
    frames_explicit_eval = parse_sse_frames(
        "".join(
            [
                f
                async for f in _make_retry_service(run_explicit_eval).stream_retry_side(
                    run_id=run_explicit_eval.id,
                    request=ArenaRetrySideRequest(side="b", run_eval=True),
                    session_id="sess-retry",
                )
            ]
        )
    )
    assert "eval_result" in [name for name, _ in frames_explicit_eval]
    assert run_explicit_eval.eval_result is not None
    assert judge_stub.calls == 4

    # 6. Retry preserves stored retrieval fields and applies request.temperature over request.config
    run_preserve = _make_stored_run(eval_result=None, error_b=None)
    run_preserve.config_b = SidePipelineConfig(
        retrieval_mode="sparse_only",
        top_k=9,
        use_reranker=False,
        fts_mode="strict_only",
        rerank_pool_size=45,
        temperature=0.2,
        strict_citations=True,
    ).model_dump(mode="json")
    _ = [
        f
        async for f in _make_retry_service(run_preserve).stream_retry_side(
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
