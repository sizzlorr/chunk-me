"""Unit tests for RerankerRegistry allowlist, lazy LRU eviction, thread safety, and Settings."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.config import Settings
from chunk_me.db.models import DocumentIndex
from chunk_me.services.reranker import (
    CURATED_FLASHRANK_MODELS,
    CURATED_RERANKER_MODELS,
    FlashRankReranker,
    LLMListwiseReranker,
    RerankCandidate,
    RerankerRegistry,
    RerankScore,
)
from chunk_me.services.retrieval import FusedCandidate, HybridRetrievalService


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
        "ce-esci-MiniLM-L12-v2",
        "ms-marco-MultiBERT-L-12",
    }
    assert expected_onnx == CURATED_FLASHRANK_MODELS
    assert expected_onnx | {"llm_listwise"} == CURATED_RERANKER_MODELS
    assert "rank_zephyr_7b_v1_full" not in CURATED_RERANKER_MODELS
    assert "rank-T5-flan" not in CURATED_RERANKER_MODELS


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
    m3 = registry.get_flashrank_reranker("ce-esci-MiniLM-L12-v2")
    assert m3.model_name == "ce-esci-MiniLM-L12-v2"
    assert registry.loaded_models() == [
        "ms-marco-MiniLM-L-12-v2",
        "ce-esci-MiniLM-L12-v2",
    ]

    # Requesting TinyBERT again recreates it and evicts MiniLM.
    m2_reloaded = registry.get_flashrank_reranker("ms-marco-TinyBERT-L-2-v2")
    assert m2_reloaded is not m2
    assert registry.loaded_models() == [
        "ce-esci-MiniLM-L12-v2",
        "ms-marco-TinyBERT-L-2-v2",
    ]
    assert created == [
        "ms-marco-MiniLM-L-12-v2",
        "ms-marco-TinyBERT-L-2-v2",
        "ce-esci-MiniLM-L12-v2",
        "ms-marco-TinyBERT-L-2-v2",
    ]


async def test_registry_thread_safety_under_concurrent_access() -> None:
    def _factory(name: str) -> FlashRankReranker:
        return FlashRankReranker(model_name=name, ranker=_SpyRanker(name))

    registry = RerankerRegistry(max_loaded_models=2, factory=_factory)
    models = [
        "ms-marco-MiniLM-L-12-v2",
        "ms-marco-TinyBERT-L-2-v2",
        "ms-marco-MultiBERT-L-12",
        "ce-esci-MiniLM-L12-v2",
    ]

    def _worker(idx: int) -> str:
        reranker = registry.get_flashrank_reranker(models[idx % len(models)])
        return reranker.model_name

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_worker, range(40)))

    assert len(results) == 40
    assert len(registry.loaded_models()) <= 2

    selected = registry.resolve("ce-esci-MiniLM-L12-v2")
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
    with pytest.raises(ValidationError):
        Settings(flashrank_model_name="rank_zephyr_7b_v1_full")  # type: ignore[arg-type]


async def test_retrieval_resolution_failure_falls_back_to_rrf_without_substituting() -> None:
    class _DummyEmbedder:
        model_name = "dummy"
        dimensions = 768

        async def embed_texts(
            self, texts: Any, *, task_type: str = "RETRIEVAL_DOCUMENT"
        ) -> list[list[float]]:
            _ = (texts, task_type)
            return []

        async def embed_query(self, query: str) -> list[float]:
            _ = query
            return [0.1] * 768

    class _StubService(HybridRetrievalService):
        async def _load_authorized_index(
            self,
            session: AsyncSession,
            *,
            document_id: Any,
            index_id: Any,
            session_id: str | None,
        ) -> DocumentIndex:
            _ = (session, session_id)
            return DocumentIndex(
                id=index_id,
                document_id=document_id,
                config_hash="d" * 64,
                strategy="recursive",
                config={"strategy": "recursive", "chunk_size": 512, "chunk_overlap": 64},
                status="ready",
                total_chunks=1,
                embedded_chunks=1,
            )

        async def _execute_retrieval_query(
            self,
            session: AsyncSession,
            *,
            index_id: Any,
            query_text: str,
            query_vec: list[float] | None,
            candidate_k: int,
            rrf_k: int,
            **_kwargs: Any,
        ) -> list[FusedCandidate]:
            _ = (session, index_id, query_text, query_vec, candidate_k, rrf_k)
            return [
                FusedCandidate(
                    chunk_id=uuid4(),
                    parent_chunk_id=None,
                    chunk_level="standard",
                    chunk_index=0,
                    content="RRF passage",
                    token_count=3,
                    page_number=1,
                    section_path=None,
                    dense_score=0.9,
                    sparse_score=0.4,
                    rrf_score=0.03,
                )
            ]

        async def _fetch_parents(
            self,
            session: AsyncSession,
            parent_ids: set[Any],
        ) -> dict[Any, Any]:
            _ = (session, parent_ids)
            return {}

    default_spy = _SpyRanker("ms-marco-MiniLM-L-12-v2")
    fallback_reranker = FlashRankReranker(model_name="ms-marco-MiniLM-L-12-v2", ranker=default_spy)
    registry_no_llm = RerankerRegistry(
        llm_reranker=None,
        factory=lambda name: FlashRankReranker(model_name=name, ranker=_SpyRanker(name)),
    )
    service = _StubService(
        embedding_provider=_DummyEmbedder(),
        reranker=fallback_reranker,
        reranker_registry=registry_no_llm,
    )

    res = await service.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="test",
        top_k=1,
        use_reranker=True,
        reranker_model="llm_listwise",
    )
    assert res.telemetry.reranker_enabled is False
    assert res.telemetry.reranker_model is None
    assert default_spy.rerank_calls == 0


def test_registry_resolves_custom_llm_reranker_model_without_mutating_singleton() -> None:
    class _DummyLLMProvider:
        async def generate_structured(self, **_kwargs: Any) -> Any:
            raise AssertionError("not called in resolution test")

    base_llm = LLMListwiseReranker(
        providers={"gemini": _DummyLLMProvider(), "openrouter": _DummyLLMProvider()},
        model_id="gemini-3.5-flash-lite",
        concurrency=3,
    )
    registry = RerankerRegistry(llm_reranker=base_llm)
    assert registry.default_llm_reranker_model == "gemini-3.5-flash-lite"

    same = registry.resolve("llm_listwise")
    assert same is base_llm

    custom = registry.resolve("llm_listwise", llm_model_id="qwen/qwen3.7-flash")
    assert isinstance(custom, LLMListwiseReranker)
    assert custom is not base_llm
    assert custom.llm_model_id == "qwen/qwen3.7-flash"
    assert base_llm.llm_model_id == "gemini-3.5-flash-lite"
    assert custom._semaphore is base_llm._semaphore

    with pytest.raises(ValueError, match="Unsupported LLM reranker model"):
        registry.resolve("llm_listwise", llm_model_id="not-in-catalog/model")
