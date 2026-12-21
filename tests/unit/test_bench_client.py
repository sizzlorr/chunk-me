"""Unit tests for M19 HTTP retry logic, document upload, index polling, and 401 re-auth."""

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx

from chunk_me.bench.client import RagBenchClient, merge_suggested_questions
from chunk_me.bench.schemas import BenchmarkQuestion
from chunk_me.schemas.chunking import RecursiveConfig, compute_config_hash
from tests.unit.bench_fixtures import sample_experiment


async def test_client_retries_429_503_uploads_and_polls_indexes(tmp_path: Path) -> None:
    doc_file = tmp_path / "manual.txt"
    doc_file.write_text("ChunkMe manual content.", encoding="utf-8")
    cfg, _ = sample_experiment(tmp_path, file_path=doc_file)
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

    assert 2.0 in sleeps
    assert sleeps.count(0.5) == 2


async def test_client_suggest_questions_retrieve_and_401_reauth(tmp_path: Path) -> None:
    from chunk_me.schemas.retrieval import RetrieveRequest

    _ = tmp_path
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

        ret = await client.retrieve(
            doc_id,
            RetrieveRequest(query="default chunk size", index_id=idx_id),
        )
        assert login_count == 2
        assert retrieve_calls == 2
        assert ret.chunks[0].page_number == 1
