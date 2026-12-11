"""Offline DeepEval golden-dataset regression suite for the pre-seeded demo documents.

Skipped by default during ``uv run pytest``. Run explicitly with:
    uv run pytest --run-evals -m eval -v
"""

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from deepeval.metrics import (
    AnswerRelevancyMetric,
    ContextualPrecisionMetric,
    FaithfulnessMetric,
)
from deepeval.models import DeepEvalBaseLLM
from deepeval.test_case import LLMTestCase, RetrievedContextData
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from chunk_me.core.config import get_settings
from chunk_me.core.database import create_db_engine, create_session_factory
from chunk_me.db.models import Document
from chunk_me.services.arena import build_grounded_rag_prompt
from chunk_me.services.embeddings import GeminiEmbeddingService
from chunk_me.services.llm.gemini import GeminiProvider
from chunk_me.services.reranker import FlashRankReranker
from chunk_me.services.retrieval import HybridRetrievalService

_DATASET_PATH = Path(__file__).with_name("golden_dataset.json")
_MIN_METRIC_SCORE = 0.70
_RETRY_IN_RE = re.compile(r"retry in (\d+(?:\.\d+)?)s", re.IGNORECASE)
_RETRY_DELAY_RE = re.compile(
    r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s",
    re.IGNORECASE,
)


class _RateLimitGate:
    """Async gate pacing Gemini API calls to stay below an RPM quota ceiling."""

    def __init__(self, rpm: float) -> None:
        self._min_interval = 60.0 / rpm if rpm > 0 else 0.0
        self._lock = asyncio.Lock()
        self._last_call = 0.0

    async def wait(self) -> None:
        """Sleep under the lock until the minimum inter-request interval elapses."""
        if self._min_interval <= 0.0:
            return
        async with self._lock:
            now = time.monotonic()
            if self._last_call > 0.0:
                elapsed = now - self._last_call
                if elapsed < self._min_interval:
                    await asyncio.sleep(self._min_interval - elapsed)
            self._last_call = time.monotonic()


def _is_quota_error(exc: Exception) -> bool:
    """Return True when ``exc`` reflects a Gemini 429 / RESOURCE_EXHAUSTED response."""
    text = str(exc)
    return "429" in text or "RESOURCE_EXHAUSTED" in text


def _extract_retry_delay_seconds(error_text: str) -> float:
    """Parse Gemini's retryDelay hint (+2s buffer), defaulting to 60s."""
    for pattern in (_RETRY_IN_RE, _RETRY_DELAY_RE):
        match = pattern.search(error_text)
        if match is not None:
            seconds = float(match.group(1)) + 2.0
            return min(max(seconds, 5.0), 75.0)
    return 60.0


async def _call_with_quota_retry[T](
    gate: _RateLimitGate,
    fn: Callable[[], Awaitable[T]],
    *,
    max_attempts: int = 3,
) -> T:
    """Pace ``fn`` via ``gate`` and back off on 429 RESOURCE_EXHAUSTED errors."""
    for attempt in range(max_attempts):
        await gate.wait()
        try:
            return await fn()
        except Exception as exc:
            if not _is_quota_error(exc) or attempt + 1 >= max_attempts:
                raise
            await asyncio.sleep(_extract_retry_delay_seconds(str(exc)))
    raise RuntimeError("Unreachable quota retry loop termination.")


def _select_cases(dataset: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Select up to ``limit`` cases round-robin across demo docs when ``limit > 0``."""
    if limit <= 0 or limit >= len(dataset):
        return dataset

    buckets: dict[str, list[dict[str, Any]]] = {}
    for case in dataset:
        buckets.setdefault(str(case["filename"]), []).append(case)

    selected: list[dict[str, Any]] = []
    groups = list(buckets.values())
    idx = 0
    while len(selected) < limit:
        added = False
        for group in groups:
            if idx < len(group):
                selected.append(group[idx])
                added = True
                if len(selected) >= limit:
                    break
        if not added:
            break
        idx += 1
    return selected


class _GeminiDeepEvalJudge(DeepEvalBaseLLM):  # type: ignore[no-untyped-call]
    """DeepEval LLM wrapper delegating evaluation calls to ChunkMe's GeminiProvider."""

    def __init__(
        self,
        provider: GeminiProvider,
        model_name: str,
        gate: _RateLimitGate,
    ) -> None:
        self._provider = provider
        self._model_name = model_name
        self._gate = gate
        super().__init__(model=model_name)

    def load_model(self, *_args: Any, **_kwargs: Any) -> "_GeminiDeepEvalJudge":
        return self

    def get_model_name(self, *_args: Any, **_kwargs: Any) -> str:
        return self._model_name

    def generate(
        self,
        prompt: str,
        schema: type[BaseModel] | None = None,
        *_args: Any,
        **_kwargs: Any,
    ) -> Any:
        return asyncio.run(self.a_generate(prompt, schema=schema))

    async def a_generate(
        self,
        prompt: str,
        schema: type[BaseModel] | None = None,
        *_args: Any,
        **_kwargs: Any,
    ) -> Any:
        if schema is not None:

            async def _structured_call() -> BaseModel:
                result = await self._provider.generate_structured(
                    prompt=prompt,
                    system_prompt=(
                        "You are an objective RAG evaluation judge. "
                        "Return valid JSON strictly conforming to the provided schema."
                    ),
                    response_model=schema,
                    model=self._model_name,
                    temperature=0.0,
                )
                return result.parsed

            return await _call_with_quota_retry(self._gate, _structured_call)

        client = self._provider._get_client()

        async def _text_call() -> str:
            response = await client.aio.models.generate_content(
                model=self._model_name,
                contents=prompt,
            )
            return response.text or ""

        return await _call_with_quota_retry(self._gate, _text_call)


@pytest.mark.eval
async def test_golden_rag_pipeline_meets_deepeval_thresholds(
    pytestconfig: pytest.Config,
) -> None:
    """Evaluate HybridRetrievalService + Gemini grounded generation across demo docs."""
    settings = get_settings()
    if settings.gemini_api_key is None or not settings.gemini_api_key.get_secret_value().strip():
        pytest.skip("GEMINI_API_KEY is required for --run-evals golden evaluation.")

    dataset: list[dict[str, Any]] = json.loads(_DATASET_PATH.read_text(encoding="utf-8"))
    eval_limit = int(pytestconfig.getoption("--eval-limit"))
    eval_rpm = float(pytestconfig.getoption("--eval-rpm"))
    cases = _select_cases(dataset, eval_limit)
    gate = _RateLimitGate(eval_rpm)

    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    embedding_provider = GeminiEmbeddingService(settings)
    reranker = FlashRankReranker(
        model_name=settings.flashrank_model_name,
        cache_dir=settings.flashrank_cache_dir,
        max_length=settings.flashrank_max_length,
    )
    retrieval = HybridRetrievalService(
        embedding_provider=embedding_provider,
        reranker=reranker,
        candidate_multiplier=settings.retrieval_candidate_multiplier,
        min_candidates=settings.retrieval_min_candidates,
    )
    gemini_provider = GeminiProvider(settings)
    judge = _GeminiDeepEvalJudge(gemini_provider, settings.judge_model, gate)

    faithfulness = FaithfulnessMetric(
        threshold=_MIN_METRIC_SCORE, model=judge, include_reason=False
    )
    relevancy = AnswerRelevancyMetric(
        threshold=_MIN_METRIC_SCORE, model=judge, include_reason=False
    )
    ctx_precision = ContextualPrecisionMetric(
        threshold=_MIN_METRIC_SCORE, model=judge, include_reason=False
    )

    try:
        async with session_factory() as session:
            demo_docs = list(
                await session.scalars(
                    select(Document)
                    .options(selectinload(Document.indexes))
                    .where(Document.is_demo.is_(True))
                )
            )
            docs_by_name = {doc.filename: doc for doc in demo_docs}
            if not docs_by_name:
                pytest.skip("No pre-seeded demo documents found; run scripts/seed_demo.py first.")

            for case in cases:
                doc = docs_by_name.get(str(case["filename"]))
                assert doc is not None, f"Missing demo document {case['filename']}"
                ready_indexes = [idx for idx in doc.indexes if idx.status == "ready"]
                assert ready_indexes, f"Demo document {doc.filename} has no ready index."

                retrieval_res = await retrieval.retrieve(
                    session,
                    document_id=doc.id,
                    index_id=ready_indexes[0].id,
                    query=str(case["query"]),
                    top_k=5,
                    use_reranker=True,
                )
                sys_prompt, user_prompt = build_grounded_rag_prompt(
                    str(case["query"]),
                    retrieval_res.chunks,
                )

                async def _generate_answer(
                    prompt: str = user_prompt,
                    system_prompt: str = sys_prompt,
                ) -> str:
                    answer_parts: list[str] = []
                    async for event in gemini_provider.stream(
                        prompt=prompt,
                        system_prompt=system_prompt,
                        model=settings.profiler_model,
                        temperature=0.1,
                    ):
                        if event.delta:
                            answer_parts.append(event.delta)
                    return "".join(answer_parts).strip()

                actual_output = await _call_with_quota_retry(gate, _generate_answer)
                retrieval_context: list[str | RetrievedContextData] = [
                    chunk.content for chunk in retrieval_res.chunks
                ]

                test_case = LLMTestCase(
                    input=str(case["query"]),
                    actual_output=actual_output,
                    expected_output=str(case["expected_output"]),
                    retrieval_context=retrieval_context,
                )

                await faithfulness.a_measure(test_case)
                await relevancy.a_measure(test_case)
                await ctx_precision.a_measure(test_case)

                assert (faithfulness.score or 0.0) >= _MIN_METRIC_SCORE, (
                    f"{case['id']} faithfulness={faithfulness.score}: {faithfulness.reason}"
                )
                assert (relevancy.score or 0.0) >= _MIN_METRIC_SCORE, (
                    f"{case['id']} relevancy={relevancy.score}: {relevancy.reason}"
                )
                assert (ctx_precision.score or 0.0) >= _MIN_METRIC_SCORE, (
                    f"{case['id']} contextual_precision={ctx_precision.score}: "
                    f"{ctx_precision.reason}"
                )
    finally:
        await engine.dispose()
