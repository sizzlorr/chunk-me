"""Shared experiment and SSE frame builders for M19 benchmark client unit tests."""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from chunk_me.bench.schemas import BenchmarkQuestion, ExperimentConfig, QuestionSet


def sample_experiment(
    tmp_path: Path,
    *,
    doc_id: UUID | None = None,
    file_path: Path | None = None,
) -> tuple[ExperimentConfig, QuestionSet]:
    """Build a minimal valid ExperimentConfig + 2-question QuestionSet."""
    _ = tmp_path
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


def make_sse_body(
    *,
    run_id: UUID,
    doc_id: UUID,
    index_id: UUID,
    query: str,
    cost_a: float = 0.002,
    cost_b: float = 0.002,
) -> bytes:
    """Serialize a full Arena SSE response stream for MockTransport tests."""
    _ = (doc_id, index_id, query)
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
