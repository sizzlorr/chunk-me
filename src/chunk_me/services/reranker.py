"""Local ONNX cross-encoder reranking adapter backed by FlashRank."""

import asyncio
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from flashrank import Ranker, RerankRequest


@dataclass(frozen=True, slots=True)
class RerankCandidate:
    """Input passage candidate passed to a cross-encoder reranker."""

    id: str
    text: str


@dataclass(frozen=True, slots=True)
class RerankScore:
    """Cross-encoder relevance score returned for a candidate ID."""

    id: str
    score: float


class Reranker(Protocol):
    """Protocol implemented by cross-encoder rerankers."""

    async def rerank(
        self,
        query: str,
        candidates: Sequence[RerankCandidate],
        *,
        top_k: int,
    ) -> list[RerankScore]:
        """Score and return up to ``top_k`` candidates ordered by descending relevance."""
        ...


class FlashRankReranker:
    """Lazy, thread-safe FlashRank ONNX reranker offloaded via ``asyncio.to_thread``."""

    def __init__(
        self,
        *,
        model_name: str = "ms-marco-MiniLM-L-12-v2",
        cache_dir: str = ".cache/flashrank",
        max_length: int = 512,
        ranker: Any | None = None,
    ) -> None:
        self._model_name = model_name
        self._cache_dir = cache_dir
        self._max_length = max_length
        self._ranker: Any | None = ranker
        self._lock = threading.Lock()

    @property
    def model_name(self) -> str:
        """Configured FlashRank ONNX model identifier."""
        return self._model_name

    @property
    def max_length(self) -> int:
        """Configured maximum token length per query-passage pair."""
        return self._max_length

    def _get_ranker_sync(self) -> Any:
        if self._ranker is None:
            with self._lock:
                if self._ranker is None:
                    Path(self._cache_dir).mkdir(parents=True, exist_ok=True)
                    self._ranker = Ranker(
                        model_name=self._model_name,
                        cache_dir=self._cache_dir,
                        max_length=self._max_length,
                    )
        return self._ranker

    def _rerank_sync(
        self,
        query: str,
        candidates: Sequence[RerankCandidate],
        top_k: int,
    ) -> list[RerankScore]:
        ranker = self._get_ranker_sync()
        passages = [{"id": item.id, "text": item.text} for item in candidates]
        raw_results: list[dict[str, Any]] = ranker.rerank(
            RerankRequest(query=query, passages=passages)
        )
        scored = [
            RerankScore(id=str(item["id"]), score=float(item["score"])) for item in raw_results
        ]
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:top_k]

    async def warmup(self) -> None:
        """Load the FlashRank ONNX model on a worker thread prior to serving traffic."""
        await asyncio.to_thread(self._get_ranker_sync)

    async def rerank(
        self,
        query: str,
        candidates: Sequence[RerankCandidate],
        *,
        top_k: int,
    ) -> list[RerankScore]:
        """Rerank ``candidates`` against ``query`` on a worker thread."""
        if not candidates or not query.strip() or top_k <= 0:
            return []
        return await asyncio.to_thread(self._rerank_sync, query, list(candidates), top_k)
