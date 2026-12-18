"""Unit tests for M19 async HTTP/SSE client, dry-run estimator, retry/budget, and publish."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from chunk_me.bench.client import (
    BenchAuthError,
    BenchEnvSettings,
    BenchPublishError,
    RagBenchClient,
    estimate_dry_run,
    load_run_state,
    merge_suggested_questions,
    resolve_passcode,
)
from chunk_me.bench.schemas import BenchmarkQuestion, ExperimentConfig, QuestionSet
from chunk_me.schemas.chunking import RecursiveConfig, compute_config_hash


def _sample_experiment(
    tmp_path: Path,
    *,
    doc_id: UUID | None = None,
    file_path: Path | None = None,
) -> tuple[ExperimentConfig, QuestionSet]:
    doc_ref: dict[str, object] = (
        {"document_id": str(doc_id)} if doc_id is not None else {"path": str(file_path)}
    )
    cfg = ExperimentConfig.model_validate(
        {
            "shared": {
                "slug": "client-test-exp",
                "title": "Client Test Experiment",
                "document": doc_ref,
                "indexes": {
                    "baseline": {"strategy": "recursive", "chunk_size": 512, "chunk_overlap": 64},
                },
                "baseline_index": "baseline",
                "model": "gemini-3.5-flash-lite",
                "judge_model": "gemini-3.5-flash-lite",
                "run_eval": True,
            },
            "batches": [
                {
                    "id": "b1",
                    "label": "Baseline No Rerank vs Rerank",
                    "mode": "ablation",
                    "side_a": {
                        "label": "Baseline",
                        "index": "baseline",
                        "is_baseline": True,
                        "pipeline_overrides": {"use_reranker": False},
                    },
                    "side_b": {
                        "label": "Rerank",
                        "index": "baseline",
                        "pipeline_overrides": {"use_reranker": True},
                    },
                }
            ],
        }
    )
    qset = QuestionSet(
        questions=[
            BenchmarkQuestion(
                id="q1",
                question="What is the default chunk size?",
                category="fact_lookup",
                expected_pages=[1],
                expected_facts=["512"],
            ),
            BenchmarkQuestion(
                id="q2",
                question="What is the CEO birth year?",
                category="abstention_probe",
                expect_abstention=True,
            ),
        ]
    )
    return cfg, qset


def _make_sse_body(
    *,
    run_id: UUID,
    doc_id: UUID,
    index_id: UUID,
    query: str,
    cost_a: float = 0.002,
    cost_b: float = 0.002,
) -> bytes:
    chunk_id = str(uuid4())
    snapshot = {
        "chunks": [
            {
                "chunk_id": chunk_id,
                "source_chunk_id": chunk_id,
                "chunk_level": "standard",
                "chunk_index": 0,
                "content": "Default chunk size is 512 tokens.",
                "token_count": 8,
                "page_number": 1,
                "section_path": "Config",
                "rrf_score": 0.05,
                "rerank_score": 0.9,
                "raw_rank": 1,
                "final_rank": 1,
                "matched_child_count": 1,
            }
        ],
        "near_miss_chunks": [],
        "telemetry": {
            "embed_ms": 10.0,
            "db_search_ms": 5.0,
            "rerank_ms": 12.0,
            "total_ms": 27.0,
            "dense_candidates": 5,
            "sparse_candidates": 3,
            "fused_candidates": 5,
            "hydrated_candidates": 1,
            "reranker_enabled": True,
            "rerank_cost_usd": 0.0,
            "strategy": "recursive",
        },
    }
    eval_payload = {
        "side_a": {
            "faithfulness": 0.95,
            "answer_relevancy": 0.9,
            "citation_accuracy": 1.0,
            "notes": "Good",
            "citation_check": {
                "cited_indices": [1],
                "valid_indices": [1],
                "invalid_indices": [],
                "total_citations": 1,
                "has_citations": True,
                "syntax_accuracy": 1.0,
            },
        },
        "side_b": {
            "faithfulness": 1.0,
            "answer_relevancy": 0.95,
            "citation_accuracy": 1.0,
            "notes": "Great",
            "citation_check": {
                "cited_indices": [1],
                "valid_indices": [1],
                "invalid_indices": [],
                "total_citations": 1,
                "has_citations": True,
                "syntax_accuracy": 1.0,
            },
        },
        "winner": "b",
        "reasoning": "Side B is more complete.",
        "judge_model": "gemini-3.5-flash-lite",
        "eval_ms": 180.0,
        "rubric": "standard",
    }
    frames = [
        (
            "run_started",
            {
                "run_id": str(run_id),
                "mode": "ablation",
                "created_at": datetime.now(tz=UTC).isoformat(),
            },
        ),
        ("retrieval", {"side": "a", **snapshot}),
        ("retrieval", {"side": "b", **snapshot}),
        ("delta", {"side": "a", "text": "Chunk size is 512 [1]."}),
        ("delta", {"side": "b", "text": "Default chunk size is 512 tokens [1]."}),
        (
            "metrics",
            {
                "side": "a",
                "model": "gemini-3.5-flash-lite",
                "ttft_ms": 80.0,
                "total_ms": 220.0,
                "input_tokens": 900,
                "output_tokens": 80,
                "cost_usd": cost_a,
            },
        ),
        (
            "metrics",
            {
                "side": "b",
                "model": "gemini-3.5-flash-lite",
                "ttft_ms": 90.0,
                "total_ms": 250.0,
                "input_tokens": 900,
                "output_tokens": 90,
                "cost_usd": cost_b,
            },
        ),
        ("streams_done", {"run_id": str(run_id)}),
        ("eval_result", eval_payload),
        (
            "done",
            {
                "run_id": str(run_id),
                "langfuse_trace_id": "trace-123",
                "langfuse_trace_url": "https://cloud.langfuse.com/trace/trace-123",
            },
        ),
    ]
    lines: list[str] = []
    for event_name, data in frames:
        lines.append(f"event: {event_name}")
        lines.append(f"data: {json.dumps(data)}")
        lines.append("")
    return "\n".join(lines).encode("utf-8")


def test_resolve_passcode_and_dry_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in (
        "ADMIN_PASSCODE",
        "DEMO_PASSCODE",
        "ADMIN_ACCESS_PASSCODE",
        "DEMO_ACCESS_PASSCODE",
    ):
        monkeypatch.delenv(var, raising=False)

    env_both = BenchEnvSettings(
        _env_file=None,  # type: ignore[call-arg]
        demo_passcode="demo-secret",  # type: ignore[arg-type]
        admin_access_passcode="admin-secret",  # type: ignore[arg-type]
    )
    assert resolve_passcode(None, env_both) == "admin-secret"
    assert resolve_passcode("cli-secret", env_both) == "cli-secret"

    env_empty = BenchEnvSettings(_env_file=None)  # type: ignore[call-arg]
    with pytest.raises(BenchAuthError):
        resolve_passcode(None, env_empty)

    cfg, qset = _sample_experiment(tmp_path, doc_id=uuid4())
    estimate = estimate_dry_run(cfg, qset)
    assert estimate.total_queries == 2
    assert estimate.answerable_queries == 1
    assert estimate.abstention_queries == 1
    assert estimate.required_indexes == ["baseline"]
    assert 0.0 < estimate.estimated_cost_usd_low < estimate.estimated_cost_usd_high


async def test_client_retries_429_503_uploads_and_polls_indexes(tmp_path: Path) -> None:
    doc_file = tmp_path / "manual.txt"
    doc_file.write_text("ChunkMe manual content.", encoding="utf-8")
    cfg, _ = _sample_experiment(tmp_path, file_path=doc_file)
    doc_id = uuid4()
    idx_id = uuid4()
    baseline_cfg = RecursiveConfig(chunk_size=512, chunk_overlap=64)
    idx_hash = compute_config_hash(baseline_cfg)
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    counters = {"list_docs": 0, "idx_polls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/auth/login":
            return httpx.Response(
                200,
                json={
                    "access_token": "jwt-token-123",
                    "token_type": "bearer",
                    "expires_in": 3600,
                    "session_id": "sess-1",
                    "role": "admin",
                },
            )
        if path == "/api/v1/documents" and request.method == "GET":
            counters["list_docs"] += 1
            if counters["list_docs"] == 1:
                return httpx.Response(
                    429,
                    headers={"Retry-After": "2"},
                    json={"detail": "slow down"},
                )
            if counters["list_docs"] == 2:
                return httpx.Response(503, json={"detail": "transient"})
            return httpx.Response(200, json=[])
        if path == "/api/v1/documents/upload":
            doc_summary = {
                "id": str(doc_id),
                "filename": "manual.txt",
                "content_type": "text/plain",
                "byte_size": 23,
                "sha256": "a" * 64,
                "is_demo": False,
                "session_id": "sess-1",
                "has_cleaned_text": False,
                "created_at": datetime.now(tz=UTC).isoformat(),
                "indexes": [],
            }
            return httpx.Response(
                201,
                json={
                    "document": doc_summary,
                    "features": {
                        "char_count": 23,
                        "word_count": 3,
                        "token_count": 5,
                        "page_count": 1,
                        "paragraph_count": 1,
                        "avg_paragraph_tokens": 5.0,
                        "header_count": 0,
                        "header_density_per_1k_tokens": 0.0,
                        "max_header_depth": 0,
                        "code_block_count": 0,
                        "code_ratio": 0.0,
                        "table_line_count": 0,
                        "table_ratio": 0.0,
                        "list_item_count": 0,
                        "detected_format": "text",
                    },
                    "recommendation": {
                        "recommended_config": baseline_cfg.model_dump(mode="json"),
                        "reasoning": "Default recursive.",
                        "confidence": 0.9,
                    },
                    "thread_id": "thread-1",
                },
            )
        if path == f"/api/v1/documents/{doc_id}" and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "id": str(doc_id),
                    "filename": "manual.txt",
                    "content_type": "text/plain",
                    "byte_size": 23,
                    "sha256": "a" * 64,
                    "is_demo": False,
                    "session_id": "sess-1",
                    "has_cleaned_text": False,
                    "created_at": datetime.now(tz=UTC).isoformat(),
                    "indexes": [],
                },
            )
        if path == f"/api/v1/documents/{doc_id}/indexes":
            return httpx.Response(
                201,
                json={
                    "id": str(idx_id),
                    "document_id": str(doc_id),
                    "config_hash": idx_hash,
                    "strategy": "recursive",
                    "config": baseline_cfg.model_dump(mode="json"),
                    "status": "pending",
                    "total_chunks": 0,
                    "embedded_chunks": 0,
                    "created_at": datetime.now(tz=UTC).isoformat(),
                },
            )
        if path == f"/api/v1/indexes/{idx_id}":
            counters["idx_polls"] += 1
            status_val = "running" if counters["idx_polls"] == 1 else "ready"
            return httpx.Response(
                200,
                json={
                    "id": str(idx_id),
                    "document_id": str(doc_id),
                    "config_hash": idx_hash,
                    "strategy": "recursive",
                    "config": baseline_cfg.model_dump(mode="json"),
                    "status": status_val,
                    "total_chunks": 4,
                    "embedded_chunks": 4 if status_val == "ready" else 2,
                    "created_at": datetime.now(tz=UTC).isoformat(),
                },
            )
        return httpx.Response(404, json={"detail": f"Unhandled {path}"})

    transport = httpx.MockTransport(handler)
    async with RagBenchClient(
        base_url="http://test.local",
        passcode="test-pass",
        transport=transport,
        sleep_fn=fake_sleep,
    ) as client:
        doc = await client.ensure_document(cfg.shared.document, tmp_path)
        assert doc.id == doc_id
        indexes = await client.ensure_indexes(doc.id, cfg.shared.indexes, poll_interval=0.5)
        assert indexes["baseline"] == idx_id

    # Verify Retry-After=2.0, transient 503 backoff=2.0, and two index polls of 0.5s
    assert 2.0 in sleeps
    assert sleeps.count(0.5) == 2


async def test_client_run_budget_guard_resume_and_publish(tmp_path: Path) -> None:
    doc_id = uuid4()
    idx_id = uuid4()
    baseline_cfg = RecursiveConfig(chunk_size=512, chunk_overlap=64)
    idx_hash = compute_config_hash(baseline_cfg)
    cfg, qset = _sample_experiment(tmp_path, doc_id=doc_id)

    arena_calls: list[dict[str, Any]] = []
    published_bodies: list[dict[str, Any]] = []
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/auth/login":
            return httpx.Response(
                200,
                json={
                    "access_token": "jwt-token-xyz",
                    "token_type": "bearer",
                    "expires_in": 3600,
                    "session_id": "sess-1",
                    "role": "admin",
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
                    "sha256": "b" * 64,
                    "is_demo": True,
                    "has_cleaned_text": False,
                    "created_at": datetime.now(tz=UTC).isoformat(),
                    "indexes": [
                        {
                            "id": str(idx_id),
                            "document_id": str(doc_id),
                            "config_hash": idx_hash,
                            "strategy": "recursive",
                            "config": baseline_cfg.model_dump(mode="json"),
                            "status": "ready",
                            "total_chunks": 5,
                            "embedded_chunks": 5,
                            "created_at": datetime.now(tz=UTC).isoformat(),
                        }
                    ],
                },
            )
        if path == "/api/v1/arena/stream":
            body = json.loads(request.content.decode("utf-8"))
            arena_calls.append(body)
            run_id = uuid4()
            sse_bytes = _make_sse_body(
                run_id=run_id,
                doc_id=doc_id,
                index_id=idx_id,
                query=str(body["query"]),
                cost_a=0.002,
                cost_b=0.002,
            )
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=sse_bytes,
            )
        if path == "/api/v1/arena/runs":
            return httpx.Response(200, json=[])
        if path == "/api/v1/results":
            payload = json.loads(request.content.decode("utf-8"))
            published_bodies.append(payload)
            report_id = uuid4()
            return httpx.Response(
                201,
                json={
                    "id": str(report_id),
                    "slug": payload["slug"],
                    "is_public": payload["is_public"],
                    "is_owner": True,
                    "title": payload["title"],
                    "document_filename": payload["document_filename"],
                    "experiment_meta": payload["experiment_meta"],
                    "run_count": len(payload["payload"]["runs"]),
                    "total_cost_usd": 0.008,
                    "failure_taxonomy": {
                        "side_a": {"total_failures": 0},
                        "side_b": {"total_failures": 0},
                        "combined": {"total_failures": 0},
                    },
                    "created_at": datetime.now(tz=UTC).isoformat(),
                    "updated_at": datetime.now(tz=UTC).isoformat(),
                    "payload": payload["payload"],
                    "conclusions_md": payload["conclusions_md"],
                },
            )
        return httpx.Response(404, json={"detail": f"Unhandled {path}"})

    transport = httpx.MockTransport(handler)
    async with RagBenchClient(
        base_url="http://test.local",
        passcode="test-pass",
        transport=transport,
        sleep_fn=fake_sleep,
    ) as client:
        # First run with --max-usd 0.003: executes q1 ($0.004), then halts before q2!
        res1 = await client.run_experiment(tmp_path, cfg, qset, max_usd=0.003)
        assert res1.executed_count == 1
        assert res1.halted_by_budget is True
        assert res1.state.total_spent_usd == 0.004
        assert (tmp_path / "runs" / "b1" / "q1.json").exists()
        assert not (tmp_path / "runs" / "b1" / "q2.json").exists()

        # Second run with higher cap resumes and skips q1, running only q2 (expect_abstention=True)
        res2 = await client.run_experiment(tmp_path, cfg, qset, max_usd=0.05)
        assert res2.skipped_count == 1
        assert res2.executed_count == 1
        assert res2.halted_by_budget is False
        assert len(arena_calls) == 2
        assert arena_calls[0]["expect_abstention"] is False
        assert arena_calls[1]["expect_abstention"] is True

        state = load_run_state(tmp_path / ".state.json")
        assert len(state.completed) == 2

        # Publish requires non-empty conclusions.md
        with pytest.raises(BenchPublishError, match=r"conclusions\.md"):
            await client.publish_experiment(tmp_path, cfg, qset)

        (tmp_path / "conclusions.md").write_text("# Conclusions\nSide B won.", encoding="utf-8")
        report = await client.publish_experiment(tmp_path, cfg, qset, is_public=True)
        assert report.slug == "client-test-exp"
        assert report.run_count == 2
        assert len(published_bodies) == 1
        assert published_bodies[0]["payload"]["runs"][1]["expect_abstention"] is True


async def test_client_suggest_questions_retrieve_and_401_reauth(tmp_path: Path) -> None:
    from chunk_me.schemas.retrieval import RetrieveRequest

    doc_id = uuid4()
    idx_id = uuid4()
    chunk_id = uuid4()
    login_count = 0
    retrieve_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal login_count, retrieve_calls
        path = request.url.path
        if path == "/api/v1/auth/login":
            login_count += 1
            return httpx.Response(
                200,
                json={
                    "access_token": f"token-{login_count}",
                    "token_type": "bearer",
                    "expires_in": 3600,
                    "session_id": "sess-1",
                    "role": "demo",
                },
            )
        if path == f"/api/v1/documents/{doc_id}/suggest-questions":
            return httpx.Response(
                200,
                json={
                    "document_id": str(doc_id),
                    "model": "gemini-3.5-flash-lite",
                    "cached": False,
                    "questions": [
                        {
                            "question": "What is the default chunk size?",
                            "category": "fact_lookup",
                            "rationale": "Duplicate check",
                        },
                        {
                            "question": "What is the CEO birth year in 2099?",
                            "category": "abstention_probe",
                            "rationale": "Out of scope",
                        },
                    ],
                },
            )
        if path == f"/api/v1/documents/{doc_id}/retrieve":
            retrieve_calls += 1
            if retrieve_calls == 1:
                return httpx.Response(401, json={"detail": "Token expired"})
            return httpx.Response(
                200,
                json={
                    "document_id": str(doc_id),
                    "index_id": str(idx_id),
                    "query": "default chunk size",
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
                        "db_search_ms": 3.0,
                        "rerank_ms": 0.0,
                        "total_ms": 8.0,
                        "dense_candidates": 3,
                        "sparse_candidates": 2,
                        "fused_candidates": 3,
                        "hydrated_candidates": 1,
                        "reranker_enabled": False,
                        "strategy": "recursive",
                    },
                },
            )
        return httpx.Response(404, json={"detail": f"Unhandled {path}"})

    transport = httpx.MockTransport(handler)
    async with RagBenchClient(
        base_url="http://test.local",
        passcode="demo-pass",
        transport=transport,
    ) as client:
        suggested = await client.suggest_questions(doc_id)
        assert len(suggested.questions) == 2

        existing = [
            BenchmarkQuestion(
                id="t1",
                question="What is the default chunk size?",
                category="fact_lookup",
                source="targeted",
            )
        ]
        merged, added = merge_suggested_questions(
            existing,
            [(q.question, q.category, q.rationale) for q in suggested.questions],
        )
        assert added == 1
        assert len(merged) == 2
        assert merged[1].id == "sq-1"
        assert merged[1].source == "suggested"
        assert merged[1].expect_abstention is True

        # Retrieve triggers 401 -> transparent re-auth -> 200
        ret = await client.retrieve(
            doc_id,
            RetrieveRequest(query="default chunk size", index_id=idx_id),
        )
        assert login_count == 2
        assert retrieve_calls == 2
        assert ret.chunks[0].page_number == 1
