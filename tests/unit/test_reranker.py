"""Unit tests for FlashRankReranker adapter, thread offloading, and ONNX smoke check."""

import threading
from typing import Any

import numpy as np

from chunk_me.services.reranker import FlashRankReranker, RerankCandidate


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
    reranker = FlashRankReranker(ranker=spy)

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
