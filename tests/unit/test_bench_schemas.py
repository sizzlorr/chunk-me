"""Unit tests for M19 benchmark experiment, question set, and state schemas."""

import json
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from chunk_me.bench.schemas import (
    BenchmarkQuestion,
    ExperimentConfig,
    build_retrieve_request,
    load_experiment_config,
    load_question_set,
    save_question_set,
    validate_experiment_cross_refs,
)
from chunk_me.schemas.arena import SidePipelineConfig


def _base_config_dict() -> dict[str, object]:
    return {
        "schema_version": 1,
        "shared": {
            "slug": "m19-test-exp",
            "title": "M19 Test Experiment",
            "document": {"path": "sample.md"},
            "indexes": {
                "baseline": {
                    "strategy": "recursive",
                    "chunk_size": 512,
                    "chunk_overlap": 64,
                },
                "treatment": {
                    "strategy": "parent_child",
                    "parent_chunk_size": 1200,
                    "child_chunk_size": 256,
                    "child_overlap": 32,
                },
            },
            "baseline_index": "baseline",
            "model": "gemini-3.5-flash-lite",
            "judge_model": "gemini-3.5-flash-lite",
            "run_eval": True,
            "pipeline_defaults": {
                "top_k": 5,
                "use_reranker": True,
                "reranker_model": "ms-marco-MiniLM-L-12-v2",
                "temperature": 0.2,
            },
        },
        "batches": [
            {
                "id": "b1_strategy",
                "label": "Recursive Baseline vs Parent-Child",
                "mode": "strategy_comparison",
                "side_a": {
                    "label": "Recursive Baseline",
                    "index": "baseline",
                    "is_baseline": True,
                },
                "side_b": {
                    "label": "Parent-Child",
                    "index": "treatment",
                },
            },
            {
                "id": "b2_ablation",
                "label": "Reranker OFF Baseline vs ON",
                "mode": "ablation",
                "side_a": {
                    "label": "Baseline No Rerank",
                    "index": "baseline",
                    "is_baseline": True,
                    "pipeline_overrides": {"use_reranker": False},
                },
                "side_b": {
                    "label": "MiniLM Rerank",
                    "index": "baseline",
                    "pipeline_overrides": {"use_reranker": True, "top_k": 7},
                },
            },
        ],
    }


def test_experiment_config_merges_shared_and_batch_overrides() -> None:
    cfg = ExperimentConfig.model_validate(_base_config_dict())
    b1 = cfg.resolve_batch("b1_strategy")
    assert b1.baseline_side == "a"
    assert b1.model_a == "gemini-3.5-flash-lite"
    assert b1.model_b == "gemini-3.5-flash-lite"
    assert b1.config_a.top_k == 5
    assert b1.config_a == b1.config_b

    b2 = cfg.resolve_batch("b2_ablation")
    assert b2.config_a.use_reranker is False
    assert b2.config_b.use_reranker is True
    assert b2.config_b.top_k == 7
    assert b2.config_b.reranker_model == "ms-marco-MiniLM-L-12-v2"


def test_baseline_warnings_flagged_for_non_default_baseline_flags() -> None:
    raw = _base_config_dict()
    shared = raw["shared"]
    assert isinstance(shared, dict)
    indexes = shared["indexes"]
    assert isinstance(indexes, dict)
    indexes["baseline"] = {
        "strategy": "recursive",
        "contextual_prefix": True,
        "table_format": "key_value",
    }
    cfg = ExperimentConfig.model_validate(raw)
    warnings = cfg.baseline_warnings()
    assert len(warnings) == 1
    assert "contextual_prefix=True" in warnings[0]
    assert "table_format='key_value'" in warnings[0]


@pytest.mark.parametrize(
    ("shared_overrides", "batch_override", "match"),
    [
        (
            {
                "indexes": {
                    "alpha": {"strategy": "recursive"},
                    "beta": {"strategy": "markdown"},
                },
                "baseline_index": None,
            },
            {
                "id": "b1",
                "label": "Alpha vs Beta",
                "mode": "strategy_comparison",
                "side_a": {"label": "Alpha", "index": "alpha"},
                "side_b": {"label": "Beta", "index": "beta"},
            },
            "Baseline-First",
        ),
        (
            {},
            {
                "id": "b1_bad_strategy",
                "label": "Bad Strategy",
                "mode": "strategy_comparison",
                "side_a": {"label": "Baseline", "index": "baseline", "is_baseline": True},
                "side_b": {
                    "label": "Treatment",
                    "index": "treatment",
                    "pipeline_overrides": {"top_k": 8},
                },
            },
            "identical pipeline configs",
        ),
        (
            {},
            {
                "id": "b2_bad_ablation",
                "label": "Bad Ablation",
                "mode": "ablation",
                "side_a": {"label": "Baseline", "index": "baseline", "is_baseline": True},
                "side_b": {"label": "Treatment", "index": "treatment"},
            },
            "single shared index",
        ),
        (
            {},
            {
                "id": "b_bad_model_idx",
                "label": "Baseline vs Flash",
                "mode": "model_comparison",
                "side_a": {
                    "label": "Baseline",
                    "index": "baseline",
                    "model": "gemini-3.5-flash-lite",
                    "is_baseline": True,
                },
                "side_b": {
                    "label": "Flash",
                    "index": "treatment",
                    "model": "gemini-3.5-flash",
                },
            },
            "model_comparison",
        ),
        (
            {},
            {
                "id": "b1_dup_qids",
                "label": "Dup QIDs",
                "mode": "strategy_comparison",
                "question_ids": ["q1", "q1"],
                "side_a": {"label": "Baseline", "index": "baseline", "is_baseline": True},
                "side_b": {"label": "Treatment", "index": "treatment"},
            },
            "Duplicate question_id",
        ),
        (
            {},
            {
                "id": "b_model_inherit",
                "label": "Treatment Model A vs B",
                "mode": "model_comparison",
                "side_a": {
                    "label": "Flash-Lite",
                    "index": "treatment",
                    "model": "gemini-3.5-flash-lite",
                },
                "side_b": {
                    "label": "Flash",
                    "model": "gemini-3.5-flash",
                },
            },
            "Baseline-First",
        ),
    ],
)
def test_experiment_config_rejects_invalid_invariants(
    shared_overrides: dict[str, object],
    batch_override: dict[str, object],
    match: str,
) -> None:
    raw = _base_config_dict()
    shared = raw["shared"]
    assert isinstance(shared, dict)
    for k, v in shared_overrides.items():
        if v is None:
            shared.pop(k, None)
        else:
            shared[k] = v
    raw["batches"] = [batch_override]
    with pytest.raises(ValidationError, match=match):
        ExperimentConfig.model_validate(raw)


def test_model_comparison_resolves_shared_and_inherited_index() -> None:
    raw = _base_config_dict()
    raw["batches"] = [
        {
            "id": "b_model",
            "label": "Flash-Lite Baseline vs Flash",
            "mode": "model_comparison",
            "side_a": {
                "label": "Flash-Lite Baseline",
                "index": "baseline",
                "model": "gemini-3.5-flash-lite",
                "is_baseline": True,
            },
            "side_b": {"label": "Flash", "index": "baseline", "model": "gemini-3.5-flash"},
        },
        {
            "id": "b_model_inherit",
            "label": "Treatment Model A vs B",
            "mode": "model_comparison",
            "side_a": {
                "label": "Flash-Lite",
                "index": "treatment",
                "model": "gemini-3.5-flash-lite",
                "is_baseline": True,
            },
            "side_b": {"label": "Flash", "model": "gemini-3.5-flash"},
        },
    ]
    cfg = ExperimentConfig.model_validate(raw)
    req = cfg.build_arena_request(
        cfg.resolve_batch("b_model"),
        document_id=uuid4(),
        index_ids_by_key={"baseline": uuid4(), "treatment": uuid4()},
        question=BenchmarkQuestion(
            id="q1",
            question="What is the SLA uptime target?",
            category="fact_lookup",
        ),
    )
    assert req.index_b_id is None
    assert req.model_b == "gemini-3.5-flash"

    resolved_inherit = cfg.resolve_batch("b_model_inherit")
    assert resolved_inherit.index_a_key == "treatment"
    assert resolved_inherit.index_b_key == "treatment"


def test_question_set_loading_abstention_and_cross_refs(tmp_path: Path) -> None:
    q_path = tmp_path / "questions.json"
    questions = [
        BenchmarkQuestion(
            id="q1",
            question="What is the maximum chunk size in recursive mode?",
            category="fact_lookup",
            source="targeted",
            expected_pages=[3],
            expected_facts=["8192"],
        ),
        BenchmarkQuestion(
            id="q2",
            question="What is the quarterly revenue of Mars Corp?",
            category="abstention_probe",
            expect_abstention=True,
            source="suggested",
        ),
    ]
    save_question_set(q_path, questions)
    loaded = load_question_set(q_path)
    assert [q.id for q in loaded.questions] == ["q1", "q2"]

    # Also accepts {"questions": [...]} object wrapper
    obj_path = tmp_path / "questions_obj.json"
    obj_path.write_text(
        json.dumps({"questions": [q.model_dump(mode="json") for q in questions]}),
        encoding="utf-8",
    )
    loaded_obj = load_question_set(obj_path)
    assert len(loaded_obj.questions) == 2

    # abstention_probe without expect_abstention=True is rejected
    with pytest.raises(ValidationError, match="expect_abstention must be true"):
        BenchmarkQuestion(
            id="q_bad",
            question="Does this document mention quantum teleportation?",
            category="abstention_probe",
            expect_abstention=False,
        )

    # Cross-reference validation catches unknown question_ids
    raw_cfg = _base_config_dict()
    batches = raw_cfg["batches"]
    assert isinstance(batches, list)
    assert isinstance(batches[0], dict)
    batches[0]["question_ids"] = ["q1", "missing_q"]
    cfg_path = tmp_path / "configs.json"
    cfg_path.write_text(json.dumps(raw_cfg), encoding="utf-8")
    cfg = load_experiment_config(cfg_path)
    with pytest.raises(ValueError, match="missing_q"):
        validate_experiment_cross_refs(cfg, loaded)


def test_build_retrieve_request_forwards_pipeline_fields() -> None:
    pipeline = SidePipelineConfig(
        retrieval_mode="dense_only",
        use_reranker=False,
        top_k=8,
        fts_mode="always_or",
        fts_length_norm=True,
        dense_weight=1.5,
        sparse_weight=0.5,
        rerank_pool_size=30,
        max_context_tokens=4000,
    )
    req = build_retrieve_request(
        pipeline,
        query="Check dynamic mapping",
        index_id=uuid4(),
        top_k_override=4,
    )
    assert req.top_k == 4
    assert req.retrieval_mode == "dense_only"
    assert req.use_reranker is False
    assert req.fts_mode == "always_or"
    assert req.fts_length_norm is True
    assert req.dense_weight == 1.5
    assert req.sparse_weight == 0.5
    assert req.rerank_pool_size == 30
    assert req.max_context_tokens == 4000
