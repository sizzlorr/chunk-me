"""Unit tests for RerankerRegistry allowlist, lazy LRU eviction, thread safety, and Settings."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from pydantic import ValidationError

from chunk_me.core.config import Settings
from chunk_me.services.reranker import (
    CURATED_FLASHRANK_MODELS,
    CURATED_RERANKER_MODELS,
    FlashRankReranker,
    RerankCandidate,
    RerankerRegistry,
    RerankScore,
)


class _SpyRanker:
    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self.rerank_calls = 0

    def rerank(self, request: Any) -> list[dict[str, Any]]:
        self.rerank_calls += 1
        return [
            {"id": passage["id"], "score": 0.9 - (idx * 0.1)}
            for idx, passage in enumerate(request.passages)
        ]


class _FakeLLMReranker:
    model_name = "llm_listwise"
    max_length = 1500

    async def rerank(
        self,
        query: str,
        candidates: Any,
        *,
        top_k: int,
    ) -> list[RerankScore]:
        _ = (query, candidates, top_k)
        return []


def test_curated_reranker_catalog_allows_onnx_and_llm_and_excludes_gguf() -> None:
    expected_onnx = {
        "ms-marco-MiniLM-L-12-v2",
        "ms-marco-TinyBERT-L-2-v2",
        "rank-T5-flan",
        "ce-esci-MiniLM-L12-v2",
        "ms-marco-MultiBERT-L-12",
    }
    assert expected_onnx == CURATED_FLASHRANK_MODELS
    assert expected_onnx | {"llm_listwise"} == CURATED_RERANKER_MODELS
    assert "rank_zephyr_7b_v1_full" not in CURATED_RERANKER_MODELS


def test_registry_rejects_unallowlisted_models_and_missing_llm_adapter() -> None:
    registry = RerankerRegistry(
        factory=lambda name: FlashRankReranker(model_name=name, ranker=_SpyRanker(name))
    )
    with pytest.raises(ValueError, match="Unsupported FlashRank model"):
        registry.get_flashrank_reranker("rank_zephyr_7b_v1_full")

    with pytest.raises(ValueError, match="Unsupported reranker model"):
        registry.resolve("rank_zephyr_7b_v1_full")

    with pytest.raises(ValueError, match="LLM listwise reranker is not configured"):
        registry.resolve("llm_listwise")

    with pytest.raises(ValueError, match="Unsupported default FlashRank model"):
        RerankerRegistry(default_model="rank_zephyr_7b_v1_full")


async def test_registry_lazy_loads_and_warms_only_default_model() -> None:
    created: list[str] = []

    def _factory(name: str) -> FlashRankReranker:
        created.append(name)
        return FlashRankReranker(model_name=name, ranker=_SpyRanker(name))

    llm_adapter = _FakeLLMReranker()
    registry = RerankerRegistry(
        default_model="ms-marco-MiniLM-L-12-v2",
        max_loaded_models=2,
        llm_reranker=llm_adapter,
        factory=_factory,
    )

    assert created == []
    assert registry.loaded_models() == []

    await registry.warmup()
    assert created == ["ms-marco-MiniLM-L-12-v2"]
    assert registry.loaded_models() == ["ms-marco-MiniLM-L-12-v2"]

    assert registry.resolve(None).model_name == "ms-marco-MiniLM-L-12-v2"  # type: ignore[attr-defined]
    assert created == ["ms-marco-MiniLM-L-12-v2"]
    assert registry.resolve("llm_listwise") is llm_adapter


def test_registry_lru_eviction_order() -> None:
    created: list[str] = []

    def _factory(name: str) -> FlashRankReranker:
        created.append(name)
        return FlashRankReranker(model_name=name, ranker=_SpyRanker(name))

    registry = RerankerRegistry(max_loaded_models=2, factory=_factory)

    m1 = registry.get_flashrank_reranker("ms-marco-MiniLM-L-12-v2")
    m2 = registry.get_flashrank_reranker("ms-marco-TinyBERT-L-2-v2")
    assert registry.loaded_models() == [
        "ms-marco-MiniLM-L-12-v2",
        "ms-marco-TinyBERT-L-2-v2",
    ]

    # Touch MiniLM so TinyBERT becomes LRU.
    assert registry.get_flashrank_reranker("ms-marco-MiniLM-L-12-v2") is m1
    assert registry.loaded_models() == [
        "ms-marco-TinyBERT-L-2-v2",
        "ms-marco-MiniLM-L-12-v2",
    ]

    # Adding a 3rd model evicts TinyBERT.
    m3 = registry.get_flashrank_reranker("rank-T5-flan")
    assert m3.model_name == "rank-T5-flan"
    assert registry.loaded_models() == [
        "ms-marco-MiniLM-L-12-v2",
        "rank-T5-flan",
    ]

    # Requesting TinyBERT again recreates it and evicts MiniLM.
    m2_reloaded = registry.get_flashrank_reranker("ms-marco-TinyBERT-L-2-v2")
    assert m2_reloaded is not m2
    assert registry.loaded_models() == [
        "rank-T5-flan",
        "ms-marco-TinyBERT-L-2-v2",
    ]
    assert created == [
        "ms-marco-MiniLM-L-12-v2",
        "ms-marco-TinyBERT-L-2-v2",
        "rank-T5-flan",
        "ms-marco-TinyBERT-L-2-v2",
    ]


async def test_registry_thread_safety_under_concurrent_access() -> None:
    def _factory(name: str) -> FlashRankReranker:
        return FlashRankReranker(model_name=name, ranker=_SpyRanker(name))

    registry = RerankerRegistry(max_loaded_models=2, factory=_factory)
    models = [
        "ms-marco-MiniLM-L-12-v2",
        "ms-marco-TinyBERT-L-2-v2",
        "rank-T5-flan",
        "ce-esci-MiniLM-L12-v2",
    ]

    def _worker(idx: int) -> str:
        reranker = registry.get_flashrank_reranker(models[idx % len(models)])
        return reranker.model_name

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_worker, range(40)))

    assert len(results) == 40
    assert len(registry.loaded_models()) <= 2

    selected = registry.resolve("rank-T5-flan")
    scores = await selected.rerank(
        "query",
        [RerankCandidate(id="a", text="alpha"), RerankCandidate(id="b", text="beta")],
        top_k=2,
    )
    assert len(scores) == 2


def test_settings_validates_flashrank_max_loaded_models_and_llm_reranker_model() -> None:
    defaults = Settings()
    assert defaults.flashrank_max_loaded_models == 2
    assert defaults.llm_reranker_model == "gemini-3.5-flash-lite"
    assert defaults.llm_reranker_timeout_seconds == 15.0

    custom = Settings(
        flashrank_max_loaded_models=4,
        llm_reranker_model="qwen/qwen3.7-flash",
    )
    assert custom.flashrank_max_loaded_models == 4
    assert custom.llm_reranker_model == "qwen/qwen3.7-flash"

    with pytest.raises(ValidationError):
        Settings(flashrank_max_loaded_models=0)
    with pytest.raises(ValidationError):
        Settings(flashrank_max_loaded_models=6)
    with pytest.raises(ValidationError):
        Settings(llm_reranker_model="not-in-catalog/model")
