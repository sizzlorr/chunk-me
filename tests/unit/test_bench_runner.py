"""Unit tests for M19 benchmark runner budget guard, resume, publish, and CLI main."""

import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest

from chunk_me.bench.client import BenchPublishError, RagBenchClient, load_run_state
from chunk_me.bench.schemas import BenchmarkQuestion, ExperimentConfig, QuestionSet
from chunk_me.schemas.chunking import RecursiveConfig, compute_config_hash
from tests.unit.bench_fixtures import make_sse_body, sample_experiment


async def test_client_run_budget_guard_resume_and_publish(tmp_path: Path) -> None:
    doc_id = uuid4()
    idx_id = uuid4()
    baseline_cfg = RecursiveConfig(chunk_size=512, chunk_overlap=64)
    idx_hash = compute_config_hash(baseline_cfg)
    cfg, qset = sample_experiment(tmp_path, doc_id=doc_id)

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
            sse_bytes = make_sse_body(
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
        res1 = await client.run_experiment(tmp_path, cfg, qset, max_usd=0.003)
        assert res1.executed_count == 1
        assert res1.halted_by_budget is True
        assert res1.state.total_spent_usd == 0.004
        assert (tmp_path / "runs" / "b1" / "q1.json").exists()
        assert not (tmp_path / "runs" / "b1" / "q2.json").exists()

        res2 = await client.run_experiment(tmp_path, cfg, qset, max_usd=0.05)
        assert res2.skipped_count == 1
        assert res2.executed_count == 1
        assert res2.halted_by_budget is False
        assert len(arena_calls) == 2
        assert arena_calls[0]["expect_abstention"] is False
        assert arena_calls[1]["expect_abstention"] is True

        state = load_run_state(tmp_path / ".state.json")
        assert len(state.completed) == 2

        with pytest.raises(BenchPublishError, match=r"conclusions\.md"):
            await client.publish_experiment(tmp_path, cfg, qset)

        (tmp_path / "conclusions.md").write_text("# Conclusions\nSide B won.", encoding="utf-8")
        report = await client.publish_experiment(tmp_path, cfg, qset, is_public=True)
        assert report.slug == "client-test-exp"
        assert report.run_count == 2
        assert len(published_bodies) == 1
        assert published_bodies[0]["payload"]["runs"][1]["expect_abstention"] is True


async def test_run_experiment_no_resume_scoped_to_selected_batches(tmp_path: Path) -> None:
    doc_id = uuid4()
    idx_id = uuid4()
    baseline_cfg = RecursiveConfig(chunk_size=512, chunk_overlap=64)
    idx_hash = compute_config_hash(baseline_cfg)

    cfg = ExperimentConfig.model_validate(
        {
            "shared": {
                "slug": "scoped-no-resume",
                "title": "Scoped No Resume",
                "document": {"document_id": str(doc_id)},
                "indexes": {"baseline": {"strategy": "recursive"}},
                "baseline_index": "baseline",
                "model": "gemini-3.5-flash-lite",
                "run_eval": False,
            },
            "batches": [
                {
                    "id": "b1",
                    "label": "Batch 1 Baseline vs Mod",
                    "mode": "ablation",
                    "side_a": {"label": "Baseline", "index": "baseline", "is_baseline": True},
                    "side_b": {
                        "label": "No Rerank",
                        "index": "baseline",
                        "pipeline_overrides": {"use_reranker": False},
                    },
                },
                {
                    "id": "b2",
                    "label": "Batch 2 Baseline vs TopK",
                    "mode": "ablation",
                    "side_a": {"label": "Baseline", "index": "baseline", "is_baseline": True},
                    "side_b": {
                        "label": "TopK 8",
                        "index": "baseline",
                        "pipeline_overrides": {"top_k": 8},
                    },
                },
            ],
        }
    )
    qset = QuestionSet(
        questions=[
            BenchmarkQuestion(
                id="q1",
                question="What is the default chunk size?",
                category="fact_lookup",
            )
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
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
        if path == f"/api/v1/documents/{doc_id}":
            return httpx.Response(
                200,
                json={
                    "id": str(doc_id),
                    "filename": "demo.md",
                    "content_type": "text/markdown",
                    "byte_size": 100,
                    "sha256": "c" * 64,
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
            sse_bytes = make_sse_body(
                run_id=uuid4(),
                doc_id=doc_id,
                index_id=idx_id,
                query="What is the default chunk size?",
                cost_a=0.001,
                cost_b=0.001,
            )
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=sse_bytes,
            )
        if path == "/api/v1/arena/runs":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    async with RagBenchClient(
        base_url="http://test.local",
        passcode="p",
        transport=httpx.MockTransport(handler),
    ) as client:
        res_all = await client.run_experiment(tmp_path, cfg, qset)
        assert set(res_all.state.completed) == {"b1:q1", "b2:q1"}
        assert res_all.state.total_spent_usd == 0.004

        res_b1 = await client.run_experiment(
            tmp_path,
            cfg,
            qset,
            batch_ids=["b1"],
            resume=False,
        )
        assert set(res_b1.state.completed) == {"b1:q1", "b2:q1"}
        assert res_b1.executed_count == 1
        assert res_b1.state.total_spent_usd == 0.004


def test_rag_bench_cli_main_validate_dry_run_analyze_and_errors(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cli_path = Path(__file__).resolve().parents[2] / "scripts" / "rag_bench.py"
    spec = importlib.util.spec_from_file_location("rag_bench_cli_under_test", cli_path)
    assert spec is not None and spec.loader is not None
    cli_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli_mod)

    doc_id = uuid4()
    idx_id = uuid4()
    cfg, qset = sample_experiment(tmp_path, doc_id=doc_id)
    (tmp_path / "configs.json").write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
    (tmp_path / "questions.json").write_text(
        json.dumps([q.model_dump(mode="json") for q in qset.questions], indent=2),
        encoding="utf-8",
    )

    assert cli_mod.main(["validate", str(tmp_path)]) == 0
    assert "VALID:" in capsys.readouterr().out

    assert cli_mod.main(["dry-run", str(tmp_path)]) == 0
    dry_out = json.loads(capsys.readouterr().out)
    assert dry_out["total_queries"] == 2

    from chunk_me.bench.schemas import atomic_write_model
    from chunk_me.schemas.arena import ArenaRunRead, RetrievalSnapshot, SideMetrics
    from chunk_me.schemas.retrieval import RetrievalTelemetry

    run = ArenaRunRead(
        id=uuid4(),
        document_id=doc_id,
        mode="ablation",
        query=qset.questions[0].question,
        index_a_id=idx_id,
        index_b_id=idx_id,
        model_a="gemini-3.5-flash-lite",
        model_b="gemini-3.5-flash-lite",
        retrieval_a=RetrievalSnapshot(
            chunks=[],
            near_miss_chunks=[],
            telemetry=RetrievalTelemetry(
                embed_ms=5.0,
                db_search_ms=4.0,
                rerank_ms=0.0,
                total_ms=9.0,
                dense_candidates=0,
                sparse_candidates=0,
                fused_candidates=0,
                hydrated_candidates=0,
                reranker_enabled=False,
                strategy="recursive",
            ),
        ),
        response_a="Answer A",
        response_b="Answer B",
        metrics_a=SideMetrics(side="a", model="gemini-3.5-flash-lite", cost_usd=0.001),
        metrics_b=SideMetrics(side="b", model="gemini-3.5-flash-lite", cost_usd=0.001),
        created_at=datetime.now(tz=UTC),
    )
    atomic_write_model(tmp_path / "runs" / "b1" / "q1.json", run)

    assert cli_mod.main(["analyze", str(tmp_path)]) == 0
    assert (tmp_path / "runs" / "analysis_summary.json").exists()

    assert cli_mod.main(["validate", str(tmp_path / "missing-dir")]) == 1
    assert "ERROR:" in capsys.readouterr().err
