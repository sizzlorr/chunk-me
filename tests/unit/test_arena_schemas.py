"""Unit tests for Arena request validation, config mirroring, and grounded RAG prompts."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from chunk_me.schemas.arena import ArenaStreamRequest, SidePipelineConfig
from chunk_me.schemas.retrieval import RetrieveRequest
from chunk_me.services.arena import build_grounded_rag_prompt
from tests.unit.arena_fixtures import sample_chunk


def test_arena_stream_request_validation_and_grounded_prompt() -> None:
    """ArenaStreamRequest enforces mode invariants and prompt formats numbered citations."""
    doc_id = uuid4()
    idx_a = uuid4()
    idx_b = uuid4()

    req_model = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="  Explain RRF  ",
        index_a_id=idx_a,
        index_b_id=idx_b,
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
    )
    assert req_model.query == "Explain RRF"
    assert req_model.index_b_id is None

    req_strat = ArenaStreamRequest(
        document_id=doc_id,
        mode="strategy_comparison",
        query="Explain RRF",
        index_a_id=idx_a,
        index_b_id=idx_b,
        model_a="gemini-3.5-flash-lite",
        judge_model="openai/gpt-4.1-mini",
    )
    assert req_strat.model_b == "gemini-3.5-flash-lite"
    assert req_strat.judge_model == "openai/gpt-4.1-mini"

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="model_comparison",
            query="Explain RRF",
            index_a_id=idx_a,
            model_a="gemini-3.5-flash-lite",
            model_b="openai/gpt-4.1-mini",
            judge_model="unknown/not-allowlisted",
        )

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="strategy_comparison",
            query="Explain RRF",
            index_a_id=idx_a,
            index_b_id=idx_a,
            model_a="gemini-3.5-flash-lite",
        )

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="model_comparison",
            query="Explain RRF",
            index_a_id=idx_a,
            model_a="unknown/model",
            model_b="gemini-3.5-flash-lite",
        )

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="model_comparison",
            query="Explain RRF",
            index_a_id=idx_a,
            model_a="gemini-3.5-flash-lite",
            model_b="openai/gpt-4.1-mini",
            config_a=SidePipelineConfig(use_reranker=True),
            config_b=SidePipelineConfig(use_reranker=False),
        )

    identical_custom = SidePipelineConfig(use_reranker=False, top_k=8)
    req_model_custom = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="Explain RRF",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
        config_a=identical_custom,
        config_b=identical_custom,
    )
    assert req_model_custom.resolved_configs() == (identical_custom, identical_custom)

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="strategy_comparison",
            query="Explain RRF",
            index_a_id=idx_a,
            index_b_id=idx_b,
            model_a="gemini-3.5-flash-lite",
            model_b="openai/gpt-4.1-mini",
        )

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="strategy_comparison",
            query="Explain RRF",
            index_a_id=idx_a,
            index_b_id=idx_b,
            model_a="gemini-3.5-flash-lite",
            config_a=SidePipelineConfig(top_k=5),
            config_b=SidePipelineConfig(top_k=8),
        )

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="ablation",
            query="Explain RRF",
            index_a_id=idx_a,
            index_b_id=idx_b,
            model_a="gemini-3.5-flash-lite",
        )

    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="ablation",
            query="Explain RRF",
            index_a_id=idx_a,
            index_b_id=idx_a,
            model_a="gemini-3.5-flash-lite",
            model_b="openai/gpt-4.1-mini",
        )

    sys_p, user_p = build_grounded_rag_prompt("Explain RRF", [sample_chunk(0, "Chunk body")])
    assert "[1]" in sys_p
    assert "[1] (Page 1 | Section Overview)\nChunk body" in user_p


def test_arena_single_side_config_mirroring_and_aligned_top_k_bounds() -> None:
    """Single-side config mirrors across shared-pipeline modes and top_k max=25 aligns."""
    doc_id = uuid4()
    idx_a = uuid4()
    idx_b = uuid4()

    custom_cfg = SidePipelineConfig(top_k=25, rerank_pool_size=35, fts_mode="strict_only")
    assert custom_cfg.top_k == 25
    assert custom_cfg.rerank_pool_size == 35
    assert SidePipelineConfig(rerank_pool_size=12).retrieval_key() != custom_cfg.retrieval_key()

    req_model_a_only = ArenaStreamRequest(
        document_id=doc_id,
        mode="model_comparison",
        query="Explain RRF",
        index_a_id=idx_a,
        model_a="gemini-3.5-flash-lite",
        model_b="openai/gpt-4.1-mini",
        top_k=25,
        config_a=custom_cfg,
    )
    assert req_model_a_only.resolved_configs() == (custom_cfg, custom_cfg)

    req_strat_b_only = ArenaStreamRequest(
        document_id=doc_id,
        mode="strategy_comparison",
        query="Explain RRF",
        index_a_id=idx_a,
        index_b_id=idx_b,
        model_a="gemini-3.5-flash-lite",
        config_b=custom_cfg,
    )
    assert req_strat_b_only.resolved_configs() == (custom_cfg, custom_cfg)

    req_retrieve = RetrieveRequest(
        query="Explain RRF", index_id=idx_a, top_k=25, rerank_pool_size=40
    )
    assert req_retrieve.top_k == 25
    assert req_retrieve.rerank_pool_size == 40

    with pytest.raises(ValidationError):
        SidePipelineConfig(top_k=26)
    with pytest.raises(ValidationError):
        RetrieveRequest(query="Explain RRF", index_id=idx_a, top_k=26)
    with pytest.raises(ValidationError):
        ArenaStreamRequest(
            document_id=doc_id,
            mode="ablation",
            query="Explain RRF",
            index_a_id=idx_a,
            model_a="gemini-3.5-flash-lite",
            top_k=26,
        )
