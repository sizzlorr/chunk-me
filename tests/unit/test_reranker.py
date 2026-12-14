"""Unit tests for FlashRankReranker adapter, thread offloading, and ONNX smoke check."""

import asyncio
import threading
import time
from typing import Any
from uuid import uuid4

import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.db.models import DocumentIndex
from chunk_me.services.reranker import FlashRankReranker, RerankCandidate, RerankScore
from chunk_me.services.retrieval import (
    FusedCandidate,
    HybridRetrievalService,
    build_relaxed_or_query,
)


class _SpyRanker:
    """Fake FlashRank ranker recording thread ID and mimicking in-place mutation."""

    def __init__(self, scores_by_id: dict[str, float]) -> None:
        self._scores_by_id = scores_by_id
        self.calls: int = 0
        self.thread_ids: list[int] = []

    def rerank(self, request: Any) -> list[dict[str, Any]]:
        self.calls += 1
        self.thread_ids.append(threading.get_ident())
        results: list[dict[str, Any]] = []
        for passage in request.passages:
            # Real FlashRank mutates passage dicts in place and returns numpy.float32 scores.
            passage["score"] = np.float32(self._scores_by_id[str(passage["id"])])
            results.append(passage)
        return results


async def test_reranker_fast_paths_empty_blank_and_zero_topk() -> None:
    """Empty candidates, blank query, or non-positive top_k return [] without invoking Ranker."""
    spy = _SpyRanker({})
    reranker = FlashRankReranker(ranker=spy, model_name="custom-flashrank", max_length=256)
    assert reranker.model_name == "custom-flashrank"
    assert reranker.max_length == 256

    assert await reranker.rerank("query", [], top_k=5) == []
    assert await reranker.rerank("   ", [RerankCandidate(id="1", text="hello")], top_k=5) == []
    assert await reranker.rerank("query", [RerankCandidate(id="1", text="hello")], top_k=0) == []
    assert spy.calls == 0


async def test_reranker_sorts_casts_floats_and_offloads_to_worker_thread() -> None:
    """Reranker casts numpy scores to float, sorts descending, truncates, and runs off-thread."""
    spy = _SpyRanker({"c1": 0.15, "c2": 0.92, "c3": 0.61})
    reranker = FlashRankReranker(ranker=spy)
    candidates = [
        RerankCandidate(id="c1", text="first"),
        RerankCandidate(id="c2", text="second"),
        RerankCandidate(id="c3", text="third"),
    ]
    main_tid = threading.get_ident()

    results = await reranker.rerank("relevant query", candidates, top_k=2)

    assert spy.calls == 1
    assert spy.thread_ids[0] != main_tid
    assert [item.id for item in results] == ["c2", "c3"]
    assert all(type(item.score) is float for item in results)
    assert results[0].score > results[1].score


async def test_flashrank_real_onnx_smoke() -> None:
    """Real ms-marco-MiniLM-L-12-v2 ONNX cross-encoder ranks relevant passage above noise."""
    reranker = FlashRankReranker(
        model_name="ms-marco-MiniLM-L-12-v2",
        cache_dir=".cache/flashrank",
    )
    candidates = [
        RerankCandidate(
            id="noise",
            text="Sourdough bread requires flour, water, salt, and fermentation in a Dutch oven.",
        ),
        RerankCandidate(
            id="relevant",
            text=(
                "Reciprocal rank fusion combines dense vector similarity and sparse lexical "
                "search rankings into one unified relevance score."
            ),
        ),
    ]

    results = await reranker.rerank(
        "How does reciprocal rank fusion combine vector and lexical search?",
        candidates,
        top_k=2,
    )

    assert len(results) == 2
    assert results[0].id == "relevant"
    assert results[0].score > results[1].score


async def test_flashrank_warmup_loads_ranker_off_thread() -> None:
    spy = _SpyRanker({})
    reranker = FlashRankReranker(ranker=spy, model_name="custom-flashrank", max_length=256)
    assert reranker.model_name == "custom-flashrank"
    assert reranker.max_length == 256
    await reranker.warmup()
    assert reranker._get_ranker_sync() is spy


def test_build_relaxed_or_query_sanitizes_and_strips_operators() -> None:
    assert (
        build_relaxed_or_query("What is RRF and how does FlashRank work?")
        == "What OR is OR RRF OR how OR does OR FlashRank OR work"
    )
    assert build_relaxed_or_query("... !!! ???") == ""
    assert build_relaxed_or_query("and or not") == ""


class _DummyEmbeddingProvider:
    model_name = "dummy"
    dimensions = 768

    async def embed_texts(
        self,
        texts: Any,
        *,
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        _ = (texts, task_type)
        return []

    async def embed_query(self, query: str) -> list[float]:
        _ = query
        return [0.1] * 768


class _SlowReranker:
    async def rerank(
        self,
        query: str,
        candidates: Any,
        *,
        top_k: int,
    ) -> list[RerankScore]:
        _ = (query, candidates, top_k)
        await asyncio.sleep(0.25)
        return []


class _TimeoutTestRetrievalService(HybridRetrievalService):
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
            config_hash="a" * 64,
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
                content="First RRF chunk.",
                token_count=4,
                page_number=1,
                section_path=None,
                dense_score=0.9,
                sparse_score=0.5,
                rrf_score=0.032,
            )
        ]

    async def _fetch_parents(self, session: AsyncSession, parent_ids: set[Any]) -> dict[Any, Any]:
        _ = (session, parent_ids)
        return {}


async def test_retrieval_rerank_timeout_falls_back_to_rrf() -> None:
    service = _TimeoutTestRetrievalService(
        embedding_provider=_DummyEmbeddingProvider(),
        reranker=_SlowReranker(),
        rerank_timeout_seconds=0.02,
    )
    started = time.perf_counter()
    res = await service.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="RRF fallback",
        top_k=5,
        use_reranker=True,
    )
    elapsed = time.perf_counter() - started
    assert elapsed < 0.2
    assert res.telemetry.reranker_enabled is False
    assert res.telemetry.rerank_timed_out is True
    assert res.telemetry.rerank_candidates == 1
    assert len(res.chunks) == 1
    assert res.chunks[0].rerank_score is None
    assert res.chunks[0].final_rank == 1


async def test_retrieval_splits_near_miss_chunks_across_rerank_rrf_small_and_budget() -> None:
    """retrieve() slices top_k chunks and up to near_miss_k runner-ups with zero extra passes."""
    from collections.abc import Sequence

    candidates = [
        FusedCandidate(
            chunk_id=uuid4(),
            parent_chunk_id=None,
            chunk_level="standard",
            chunk_index=idx,
            content=f"Passage {idx}",
            token_count=100,
            page_number=1,
            section_path=f"S{idx}",
            dense_score=0.9 - idx * 0.05,
            sparse_score=0.5,
            rrf_score=0.05 - idx * 0.005,
        )
        for idx in range(7)
    ]

    class _PoolTestRetrievalService(HybridRetrievalService):
        def __init__(self, pool: Sequence[FusedCandidate], **kwargs: Any) -> None:
            super().__init__(**kwargs)
            self._pool = list(pool)
            self.candidate_ks: list[int] = []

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
                config_hash="b" * 64,
                strategy="recursive",
                config={"strategy": "recursive", "chunk_size": 512, "chunk_overlap": 64},
                status="ready",
                total_chunks=len(self._pool),
                embedded_chunks=len(self._pool),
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
            _ = (session, index_id, query_text, query_vec, rrf_k)
            self.candidate_ks.append(candidate_k)
            return self._pool[:candidate_k]

        async def _fetch_parents(
            self,
            session: AsyncSession,
            parent_ids: set[Any],
        ) -> dict[Any, Any]:
            _ = (session, parent_ids)
            return {}

    class _ReverseReranker:
        model_name = "ms-marco-MiniLM-L-12-v2"
        max_length = 512

        def __init__(self) -> None:
            self.calls = 0
            self.pool_sizes: list[int] = []

        async def rerank(
            self,
            query: str,
            items: Sequence[RerankCandidate],
            *,
            top_k: int,
        ) -> list[RerankScore]:
            _ = query
            self.calls += 1
            self.pool_sizes.append(len(items))
            scored = [
                RerankScore(id=item.id, score=float(idx + 1) / 10.0)
                for idx, item in enumerate(items)
            ]
            scored.sort(key=lambda s: s.score, reverse=True)
            return scored[:top_k]

    reranker = _ReverseReranker()
    service = _PoolTestRetrievalService(
        candidates,
        embedding_provider=_DummyEmbeddingProvider(),
        reranker=reranker,
        min_candidates=10,
    )

    # 1. FlashRank enabled -> 1 rerank call produces top_k=2 + near_miss_k=3 runner-ups
    reranked_res = await service.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="test",
        top_k=2,
        near_miss_k=3,
        use_reranker=True,
    )
    assert reranker.calls == 1
    assert [c.content for c in reranked_res.chunks] == ["Passage 6", "Passage 5"]
    assert [c.content for c in reranked_res.near_miss_chunks] == [
        "Passage 4",
        "Passage 3",
        "Passage 2",
    ]
    assert reranked_res.telemetry.context_tokens == 200

    # 2. FlashRank disabled -> RRF fallback splits top_k=2 + near_miss_k=3
    rrf_res = await service.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="test",
        top_k=2,
        near_miss_k=3,
        use_reranker=False,
    )
    assert [c.content for c in rrf_res.chunks] == ["Passage 0", "Passage 1"]
    assert [c.content for c in rrf_res.near_miss_chunks] == [
        "Passage 2",
        "Passage 3",
        "Passage 4",
    ]

    # 3. max_context_tokens overflow pushes dropped chunks to the front of near_miss_chunks
    budget_res = await service.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="test",
        top_k=3,
        near_miss_k=3,
        use_reranker=False,
        max_context_tokens=200,
    )
    assert [c.content for c in budget_res.chunks] == ["Passage 0", "Passage 1"]
    assert [c.content for c in budget_res.near_miss_chunks] == [
        "Passage 2",
        "Passage 3",
        "Passage 4",
    ]

    # 4. Small pool (<= top_k) yields empty near_miss_chunks
    small_service = _PoolTestRetrievalService(
        candidates[:2],
        embedding_provider=_DummyEmbeddingProvider(),
        reranker=reranker,
        min_candidates=10,
    )
    small_res = await small_service.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="test",
        top_k=5,
        near_miss_k=3,
        use_reranker=True,
    )
    assert len(small_res.chunks) == 2
    assert small_res.near_miss_chunks == []

    # 5. near_miss_k must NOT inflate DB candidate_k or FlashRank pool_size beyond top_k bounds
    bounded_reranker = _ReverseReranker()
    bounded_service = _PoolTestRetrievalService(
        candidates,
        embedding_provider=_DummyEmbeddingProvider(),
        reranker=bounded_reranker,
        candidate_multiplier=1,
        min_candidates=3,
        rerank_pool_multiplier=1,
        min_rerank_pool=4,
    )
    bounded_res = await bounded_service.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="test",
        top_k=3,
        near_miss_k=3,
        use_reranker=True,
    )
    assert bounded_service.candidate_ks == [3]
    assert bounded_reranker.pool_sizes == [3]
    assert len(bounded_res.chunks) == 3
    assert bounded_res.near_miss_chunks == []

    # When pool_size > top_k (e.g. min_rerank_pool=5, top_k=3), near-misses come for free
    free_reranker = _ReverseReranker()
    free_service = _PoolTestRetrievalService(
        candidates,
        embedding_provider=_DummyEmbeddingProvider(),
        reranker=free_reranker,
        candidate_multiplier=2,
        min_candidates=6,
        rerank_pool_multiplier=1,
        min_rerank_pool=5,
    )
    free_res = await free_service.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="test",
        top_k=3,
        near_miss_k=3,
        use_reranker=True,
    )
    assert free_service.candidate_ks == [6]
    assert free_reranker.pool_sizes == [5]
    assert free_res.telemetry.rerank_candidates == 5
    assert free_res.telemetry.reranker_model == "ms-marco-MiniLM-L-12-v2"
    assert free_res.telemetry.reranker_max_length == 512
    assert free_res.telemetry.rerank_timed_out is False
    assert len(free_res.chunks) == 3
    assert len(free_res.near_miss_chunks) == 2

    # Explicit per-request rerank_pool_size overrides configured pool multiplier/min
    override_res = await free_service.retrieve(
        None,  # type: ignore[arg-type]
        document_id=uuid4(),
        index_id=uuid4(),
        query="test",
        top_k=3,
        near_miss_k=3,
        use_reranker=True,
        rerank_pool_size=6,
    )
    assert free_reranker.pool_sizes[-1] == 6
    assert override_res.telemetry.rerank_candidates == 6
    assert len(override_res.near_miss_chunks) == 3
