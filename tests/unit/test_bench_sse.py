"""Unit tests for M19 SSE frame parsing, mid-stream retry resets, and error isolation."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest

from chunk_me.bench.client import BenchClientError, RagBenchClient
from chunk_me.bench.sse import SseRunAccumulator, consume_sse_lines
from chunk_me.schemas.arena import ArenaStreamRequest
from tests.unit.bench_fixtures import make_sse_body, sample_experiment


async def test_client_sse_retry_resets_accumulator_and_preserves_headers(tmp_path: Path) -> None:
    doc_id = uuid4()
    idx_id = uuid4()
    cfg, qset = sample_experiment(tmp_path, doc_id=doc_id)
    resolved = cfg.resolve_batch("b1")
    req = cfg.build_arena_request(
        resolved,
        document_id=doc_id,
        index_ids_by_key={"baseline": idx_id},
        question=qset.questions[0],
    )

    stream_attempts = 0
    seen_custom_headers: list[str | None] = []
    get_attempts = 0

    class _PartialBrokenStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> Any:
            run_id = uuid4()
            yield (
                f"event: run_started\n"
                f"data: {json.dumps({'run_id': str(run_id), 'mode': 'ablation'})}\n\n"
                f"event: delta\n"
                f"data: {json.dumps({'side': 'a', 'text': 'STALE_PART '})}\n\n"
            ).encode()
            raise httpx.ReadError("Mid-stream connection drop")

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal stream_attempts, get_attempts
        path = request.url.path
        if path == "/api/v1/auth/login":
            return httpx.Response(
                200,
                json={
                    "access_token": "tok",
                    "token_type": "bearer",
                    "expires_in": 3600,
                    "session_id": "s1",
                    "role": "admin",
                },
            )
        if path == "/api/v1/arena/stream":
            stream_attempts += 1
            if stream_attempts == 1:
                return httpx.Response(200, stream=_PartialBrokenStream())
            sse_bytes = make_sse_body(
                run_id=uuid4(),
                doc_id=doc_id,
                index_id=idx_id,
                query=req.query,
            )
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=sse_bytes,
            )
        if path == "/api/v1/arena/runs":
            return httpx.Response(200, json=[])
        if path == "/api/v1/custom-header-check":
            get_attempts += 1
            seen_custom_headers.append(request.headers.get("x-custom-trace"))
            if get_attempts == 1:
                return httpx.Response(401, json={"detail": "expired"})
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404)

    async def noop_sleep(_sec: float) -> None:
        return None

    async with RagBenchClient(
        base_url="http://test.local",
        passcode="p",
        transport=httpx.MockTransport(handler),
        max_retries=0,
        sleep_fn=noop_sleep,
    ) as client:
        # 401 re-auth works even with max_retries=0 and preserves caller headers
        resp = await client._request_with_retry(
            "GET",
            "/api/v1/custom-header-check",
            headers={"X-Custom-Trace": "keep-me"},
        )
        assert resp.status_code == 200
        assert seen_custom_headers == ["keep-me", "keep-me"]

    async with RagBenchClient(
        base_url="http://test.local",
        passcode="p",
        transport=httpx.MockTransport(handler),
        max_retries=1,
        sleep_fn=noop_sleep,
    ) as client:
        run = await client.stream_arena_run(req)
        assert stream_attempts == 2
        assert "STALE_PART" not in run.response_a
        assert run.response_a == "Chunk size is 512 [1]."


async def test_client_shared_retrieval_sse_errors_stream_retries_and_demo_guard(
    tmp_path: Path,
) -> None:
    doc_id = uuid4()
    idx_id = uuid4()
    chunk_id = uuid4()
    cfg, qset = sample_experiment(tmp_path, doc_id=doc_id)
    resolved = cfg.resolve_batch("b1")
    req = cfg.build_arena_request(
        resolved,
        document_id=doc_id,
        index_ids_by_key={"baseline": idx_id},
        question=qset.questions[0],
    )

    login_calls = 0
    stream_calls = 0
    sleeps: list[float] = []
    mode_case = "shared_and_retry"

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    def _sse(frames: list[tuple[str, dict[str, object]]]) -> bytes:
        lines: list[str] = []
        for ev, data in frames:
            lines.append(f"event: {ev}")
            lines.append(f"data: {json.dumps(data)}")
            lines.append("")
        return "\n".join(lines).encode()

    snapshot_payload: dict[str, object] = {
        "chunks": [
            {
                "chunk_id": str(chunk_id),
                "source_chunk_id": str(chunk_id),
                "chunk_level": "standard",
                "chunk_index": 0,
                "content": "Default chunk size is 512.",
                "token_count": 6,
                "page_number": 1,
                "rrf_score": 0.05,
                "raw_rank": 1,
                "final_rank": 1,
            }
        ],
        "near_miss_chunks": [],
        "telemetry": {
            "embed_ms": 5.0,
            "db_search_ms": 4.0,
            "rerank_ms": 0.0,
            "total_ms": 9.0,
            "dense_candidates": 2,
            "sparse_candidates": 1,
            "fused_candidates": 2,
            "hydrated_candidates": 1,
            "reranker_enabled": False,
            "strategy": "recursive",
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal login_calls, stream_calls
        path = request.url.path
        if path == "/api/v1/auth/login":
            login_calls += 1
            if login_calls == 1:
                return httpx.Response(503, json={"detail": "auth warmup"})
            return httpx.Response(
                200,
                json={
                    "access_token": f"tok-{login_calls}",
                    "token_type": "bearer",
                    "expires_in": 3600,
                    "session_id": "s1",
                    "role": "demo",
                },
            )
        if path == f"/api/v1/documents/{doc_id}":
            return httpx.Response(
                200,
                json={
                    "id": str(doc_id),
                    "filename": "demo.md",
                    "content_type": "text/markdown",
                    "byte_size": 100,
                    "sha256": "d" * 64,
                    "is_demo": True,
                    "has_cleaned_text": False,
                    "created_at": datetime.now(tz=UTC).isoformat(),
                    "indexes": [],
                },
            )
        if path == "/api/v1/arena/runs":
            return httpx.Response(200, json=[])
        if path == "/api/v1/arena/stream":
            stream_calls += 1
            if mode_case == "shared_and_retry":
                if stream_calls == 1:
                    return httpx.Response(401, json={"detail": "expired"})
                if stream_calls == 2:
                    return httpx.Response(
                        429,
                        headers={"Retry-After": "1"},
                        json={"detail": "rate limit"},
                    )
                if stream_calls == 3:
                    return httpx.Response(503, json={"detail": "upstream"})
                run_id = uuid4()
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/event-stream"},
                    content=_sse(
                        [
                            ("run_started", {"run_id": str(run_id)}),
                            ("retrieval", {"side": "shared", **snapshot_payload}),
                            ("delta", {"side": "a", "text": "Shared A"}),
                            ("delta", {"side": "b", "text": "Shared B"}),
                            (
                                "metrics",
                                {
                                    "side": "a",
                                    "model": "gemini-3.5-flash-lite",
                                    "cost_usd": 0.001,
                                },
                            ),
                            (
                                "metrics",
                                {
                                    "side": "b",
                                    "model": "gemini-3.5-flash-lite",
                                    "cost_usd": 0.001,
                                },
                            ),
                            ("done", {"run_id": str(run_id)}),
                        ]
                    ),
                )
            if mode_case == "side_error":
                run_id = uuid4()
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/event-stream"},
                    content=_sse(
                        [
                            ("run_started", {"run_id": str(run_id)}),
                            ("retrieval", {"side": "shared", **snapshot_payload}),
                            ("error", {"side": "a", "message": "Side A provider timeout"}),
                            ("delta", {"side": "b", "text": "Side B survived"}),
                            (
                                "metrics",
                                {
                                    "side": "a",
                                    "model": "gemini-3.5-flash-lite",
                                    "error": "Side A provider timeout",
                                },
                            ),
                            (
                                "metrics",
                                {
                                    "side": "b",
                                    "model": "gemini-3.5-flash-lite",
                                    "cost_usd": 0.001,
                                },
                            ),
                            ("done", {"run_id": str(run_id)}),
                        ]
                    ),
                )
            if mode_case == "global_error":
                run_id = uuid4()
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/event-stream"},
                    content=_sse(
                        [
                            ("run_started", {"run_id": str(run_id)}),
                            ("error", {"side": "global", "message": "Retrieval failed"}),
                            ("done", {"run_id": str(run_id)}),
                        ]
                    ),
                )
        return httpx.Response(404)

    async with RagBenchClient(
        base_url="http://test.local",
        passcode="demo-pass",
        transport=httpx.MockTransport(handler),
        sleep_fn=fake_sleep,
    ) as client:
        run_shared = await client.stream_arena_run(req)
        assert login_calls == 3
        assert stream_calls == 4
        assert run_shared.retrieval_a is not None
        assert run_shared.retrieval_b is None
        assert run_shared.response_a == "Shared A"
        assert run_shared.response_b == "Shared B"
        assert 1.0 in sleeps

        mode_case = "side_error"
        run_side_err = await client.stream_arena_run(req)
        assert run_side_err.metrics_a.error == "Side A provider timeout"
        assert run_side_err.response_b == "Side B survived"

        mode_case = "global_error"
        with pytest.raises(BenchClientError, match="Retrieval failed"):
            await client.stream_arena_run(req)

        with pytest.raises(BenchClientError, match="read-only"):
            await client.ensure_indexes(doc_id, cfg.shared.indexes)


async def test_consume_sse_lines_builds_run_from_split_frames() -> None:
    doc_id = uuid4()
    idx_id = uuid4()
    run_id = uuid4()
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="What is the default chunk size?",
        index_a_id=idx_id,
        model_a="gemini-3.5-flash-lite",
    )
    raw_sse = make_sse_body(
        run_id=run_id,
        doc_id=doc_id,
        index_id=idx_id,
        query=req.query,
    ).decode("utf-8")

    async def _line_iter() -> Any:
        yield ": heartbeat"
        for line in raw_sse.splitlines():
            yield line

    acc = SseRunAccumulator(req)
    await consume_sse_lines(_line_iter(), acc)
    run = acc.to_arena_run_read()
    assert run.id == run_id
    assert run.response_a == "Chunk size is 512 [1]."
    assert run.response_b == "Default chunk size is 512 tokens [1]."
    assert run.langfuse_trace_id == "trace-123"


async def test_sse_accumulator_rejects_missing_done_and_client_retries_clean_eof() -> None:
    """Clean proxy EOF before event: done raises BenchClientError and triggers client retry."""
    doc_id = uuid4()
    idx_id = uuid4()
    req = ArenaStreamRequest(
        document_id=doc_id,
        mode="ablation",
        query="Test premature EOF",
        index_a_id=idx_id,
        model_a="gemini-3.5-flash-lite",
    )
    truncated_sse = (
        f"event: run_started\n"
        f"data: {json.dumps({'run_id': str(uuid4()), 'mode': 'ablation'})}\n\n"
        f"event: delta\n"
        f"data: {json.dumps({'side': 'a', 'text': 'TRUNCATED'})}\n\n"
    )

    async def _truncated_lines() -> Any:
        for line in truncated_sse.splitlines():
            yield line

    acc = SseRunAccumulator(req)
    await consume_sse_lines(_truncated_lines(), acc)
    assert acc.done_received is False
    with pytest.raises(BenchClientError, match="before receiving 'done'"):
        acc.to_arena_run_read()

    # Bare event: done (no data line) and empty data line both mark done_received=True
    for done_wire in ("event: done\n\n", "event: done\ndata: \n\n"):

        async def _done_lines(raw: str = done_wire) -> Any:
            for line in raw.splitlines():
                yield line

        acc_done = SseRunAccumulator(req)
        await consume_sse_lines(_done_lines(), acc_done)
        assert acc_done.done_received is True

    attempts = 0
    always_truncate = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        if request.url.path == "/api/v1/auth/login":
            return httpx.Response(
                200,
                json={
                    "access_token": "tok",
                    "token_type": "bearer",
                    "expires_in": 3600,
                    "session_id": "s1",
                    "role": "admin",
                },
            )
        if request.url.path == "/api/v1/arena/stream":
            attempts += 1
            if always_truncate or attempts == 1:
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/event-stream"},
                    content=truncated_sse.encode("utf-8"),
                )
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=make_sse_body(
                    run_id=uuid4(),
                    doc_id=doc_id,
                    index_id=idx_id,
                    query=req.query,
                ),
            )
        if request.url.path == "/api/v1/arena/runs":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    async def noop_sleep(_sec: float) -> None:
        return None

    async with RagBenchClient(
        base_url="http://test.local",
        passcode="p",
        transport=httpx.MockTransport(handler),
        max_retries=1,
        sleep_fn=noop_sleep,
    ) as client:
        run = await client.stream_arena_run(req)
        assert attempts == 2
        assert "TRUNCATED" not in run.response_a
        assert run.response_a == "Chunk size is 512 [1]."

        attempts = 0
        always_truncate = True
        with pytest.raises(BenchClientError, match="before receiving 'done'"):
            await client.stream_arena_run(req)
        assert attempts == 2
