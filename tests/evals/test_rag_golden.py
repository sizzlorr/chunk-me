"""Offline DeepEval golden-dataset regression suite for demo and user-uploaded documents.

Skipped by default during ``uv run pytest``. Run explicitly with:
    uv run pytest --run-evals -m eval -v
    uv run pytest --run-evals --eval-dataset path/to/exported_case.json -m eval -v
"""

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from chunk_me.core.config import get_settings
from chunk_me.core.database import create_db_engine, create_session_factory
from chunk_me.db.models import Document, DocumentIndex
from chunk_me.services.arena import build_grounded_rag_prompt
from chunk_me.services.embeddings import (
    EmbeddingProvider,
    GeminiEmbeddingService,
    OpenRouterEmbeddingService,
)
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


def _load_eval_cases(dataset_path: Path) -> list[dict[str, Any]]:
    """Load golden eval cases from either a JSON array or a single exported case object."""
    parsed: object = json.loads(dataset_path.read_text(encoding="utf-8"))
    if isinstance(parsed, dict):
        return [dict(parsed)]
    if isinstance(parsed, list) and all(isinstance(item, dict) for item in parsed):
        return [dict(item) for item in parsed]
    raise ValueError(
        f"Expected JSON array or single case object in {dataset_path}, got {type(parsed).__name__}."
    )


def _timestamp_sort_key(dt: datetime | None) -> float:
    return dt.timestamp() if dt is not None else 0.0


def _pick_ready_index(
    doc: Document,
    *,
    preferred_index_id: object | None = None,
) -> DocumentIndex | None:
    ready_indexes = [idx for idx in doc.indexes if idx.status == "ready"]
    if not ready_indexes:
        return None
    if preferred_index_id is not None and str(preferred_index_id).strip():
        target_id = str(preferred_index_id).strip()
        for idx in ready_indexes:
            if str(idx.id) == target_id:
                return idx
    ready_indexes.sort(key=lambda idx: _timestamp_sort_key(idx.created_at), reverse=True)
    return ready_indexes[0]


def _resolve_case_document_and_index(
    docs: Sequence[Document],
    case: Mapping[str, Any],
) -> tuple[Document, DocumentIndex] | None:
    """Resolve a demo or user-uploaded document + ready index for an eval case."""
    ready_docs = [doc for doc in docs if any(idx.status == "ready" for idx in doc.indexes)]
    preferred_index_id = case.get("index_id")

    raw_doc_id = case.get("document_id")
    if raw_doc_id is not None and str(raw_doc_id).strip():
        target_doc_id = str(raw_doc_id).strip()
        for doc in ready_docs:
            if str(doc.id) == target_doc_id:
                picked = _pick_ready_index(doc, preferred_index_id=preferred_index_id)
                if picked is not None:
                    return doc, picked

    filename = str(case.get("filename", ""))
    matches = [doc for doc in ready_docs if doc.filename == filename]
    if not matches:
        return None
    matches.sort(
        key=lambda doc: (bool(doc.is_demo), _timestamp_sort_key(doc.created_at)),
        reverse=True,
    )
    chosen_doc = matches[0]
    chosen_index = _pick_ready_index(chosen_doc, preferred_index_id=preferred_index_id)
    if chosen_index is None:
        return None
    return chosen_doc, chosen_index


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


def _build_gemini_deepeval_judge(
    provider: GeminiProvider,
    model_name: str,
    gate: _RateLimitGate,
) -> Any:
    """Lazily instantiate a DeepEvalBaseLLM wrapper so collection skips deepeval import."""
    from deepeval.models import DeepEvalBaseLLM

    class _GeminiDeepEvalJudge(DeepEvalBaseLLM):  # type: ignore[no-untyped-call]
        """DeepEval LLM wrapper delegating evaluation calls to ChunkMe's GeminiProvider."""

        def __init__(self) -> None:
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

    return _GeminiDeepEvalJudge()


@pytest.mark.eval
async def test_golden_rag_pipeline_meets_deepeval_thresholds(
    pytestconfig: pytest.Config,
) -> None:
    """Evaluate HybridRetrievalService + Gemini grounded generation across demo docs."""
    from deepeval.metrics import (
        AnswerRelevancyMetric,
        ContextualPrecisionMetric,
        FaithfulnessMetric,
    )
    from deepeval.test_case import LLMTestCase, RetrievedContextData

    settings = get_settings()
    if settings.gemini_api_key is None or not settings.gemini_api_key.get_secret_value().strip():
        pytest.skip("GEMINI_API_KEY is required for --run-evals golden evaluation.")

    raw_dataset_path = str(pytestconfig.getoption("--eval-dataset") or "").strip()
    dataset_path = Path(raw_dataset_path) if raw_dataset_path else _DATASET_PATH
    dataset = _load_eval_cases(dataset_path)
    eval_limit = int(pytestconfig.getoption("--eval-limit"))
    eval_rpm = float(pytestconfig.getoption("--eval-rpm"))
    cases = _select_cases(dataset, eval_limit)
    gate = _RateLimitGate(eval_rpm)

    engine = create_db_engine(settings)
    session_factory = create_session_factory(engine)
    embedding_provider = GeminiEmbeddingService(settings)
    openrouter_embedder: OpenRouterEmbeddingService | None = None
    embedding_providers: dict[str, EmbeddingProvider] = {"gemini": embedding_provider}
    if (
        settings.openrouter_api_key is not None
        and settings.openrouter_api_key.get_secret_value().strip()
    ):
        openrouter_embedder = OpenRouterEmbeddingService(settings)
        embedding_providers["openrouter"] = openrouter_embedder

    reranker = FlashRankReranker(
        model_name=settings.flashrank_model_name,
        cache_dir=settings.flashrank_cache_dir,
        max_length=settings.flashrank_max_length,
    )
    retrieval = HybridRetrievalService(
        embedding_provider=embedding_provider,
        embedding_providers=embedding_providers,
        reranker=reranker,
        candidate_multiplier=settings.retrieval_candidate_multiplier,
        min_candidates=settings.retrieval_min_candidates,
    )
    gemini_provider = GeminiProvider(settings)
    judge = _build_gemini_deepeval_judge(gemini_provider, settings.judge_model, gate)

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
            all_docs = list(
                await session.scalars(
                    select(Document)
                    .options(selectinload(Document.indexes))
                    .order_by(Document.is_demo.desc(), Document.created_at.desc())
                )
            )
            if not all_docs:
                pytest.skip(
                    "No documents found in PostgreSQL; run scripts/seed_demo.py or upload & index "
                    "a document first."
                )

            for case in cases:
                resolved = _resolve_case_document_and_index(all_docs, case)
                assert resolved is not None, (
                    f"Missing indexed document '{case['filename']}' "
                    "(upload & index it in ChunkMe or run scripts/seed_demo.py)."
                )
                doc, target_index = resolved

                retrieval_res = await retrieval.retrieve(
                    session,
                    document_id=doc.id,
                    index_id=target_index.id,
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
        if openrouter_embedder is not None:
            await openrouter_embedder.aclose()
        await engine.dispose()


def test_load_eval_cases_accepts_list_and_single_exported_object(tmp_path: Path) -> None:
    """_load_eval_cases supports golden arrays and single ExportEvalModal JSON files."""
    single_file = tmp_path / "exported_case.json"
    single_case = {
        "id": "pico_pio_sm",
        "filename": "pico-sdk.pdf",
        "query": "How do PIO state machines work?",
        "expected_output": "PIO runs deterministic state machines.",
        "expected_facts": ["state machines"],
    }
    single_file.write_text(json.dumps(single_case), encoding="utf-8")
    loaded_single = _load_eval_cases(single_file)
    assert loaded_single == [single_case]

    array_file = tmp_path / "golden_dataset.json"
    array_file.write_text(json.dumps([single_case]), encoding="utf-8")
    loaded_array = _load_eval_cases(array_file)
    assert loaded_array == [single_case]

    bad_file = tmp_path / "invalid.json"
    bad_file.write_text('"not-a-case"', encoding="utf-8")
    with pytest.raises(ValueError, match="Expected JSON array or single case object"):
        _load_eval_cases(bad_file)


def test_resolve_case_document_and_index_supports_uploaded_and_demo_docs() -> None:
    """Resolver finds user uploads, skips non-ready indexes, and prefers demo docs on ties."""

    def _make_index(
        *,
        status: str,
        created_at: datetime,
        strategy: str = "recursive",
    ) -> DocumentIndex:
        return DocumentIndex(
            id=uuid4(),
            document_id=uuid4(),
            config_hash=uuid4().hex,
            strategy=strategy,
            config={},
            status=status,
            total_chunks=10,
            embedded_chunks=10 if status == "ready" else 0,
            created_at=created_at,
        )

    def _make_doc(
        *,
        filename: str,
        is_demo: bool,
        created_at: datetime,
        indexes: list[DocumentIndex],
    ) -> Document:
        return Document(
            id=uuid4(),
            session_id=None if is_demo else "sess-1",
            is_demo=is_demo,
            filename=filename,
            content_type="application/pdf",
            byte_size=128,
            sha256="a" * 64,
            raw_text="Sample text",
            page_map=[],
            created_at=created_at,
            indexes=indexes,
        )

    t1 = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
    t3 = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)

    failed_upload = _make_doc(
        filename="user-manual.pdf",
        is_demo=False,
        created_at=t3,
        indexes=[_make_index(status="failed", created_at=t3)],
    )
    older_ready_upload = _make_doc(
        filename="user-manual.pdf",
        is_demo=False,
        created_at=t1,
        indexes=[_make_index(status="ready", created_at=t1, strategy="recursive")],
    )
    newer_ready_idx_old = _make_index(status="ready", created_at=t1, strategy="recursive")
    newer_ready_idx_new = _make_index(status="ready", created_at=t2, strategy="parent_child")
    newer_ready_upload = _make_doc(
        filename="user-manual.pdf",
        is_demo=False,
        created_at=t2,
        indexes=[newer_ready_idx_old, newer_ready_idx_new],
    )

    resolved_upload = _resolve_case_document_and_index(
        [failed_upload, older_ready_upload, newer_ready_upload],
        {"filename": "user-manual.pdf"},
    )
    assert resolved_upload == (newer_ready_upload, newer_ready_idx_new)

    # Explicit document_id + index_id targets the requested upload and index.
    resolved_explicit = _resolve_case_document_and_index(
        [failed_upload, older_ready_upload, newer_ready_upload],
        {
            "filename": "user-manual.pdf",
            "document_id": str(newer_ready_upload.id),
            "index_id": str(newer_ready_idx_old.id),
        },
    )
    assert resolved_explicit == (newer_ready_upload, newer_ready_idx_old)

    # When both demo and user-uploaded doc share a filename, demo doc is preferred.
    demo_idx = _make_index(status="ready", created_at=t1, strategy="markdown")
    demo_doc = _make_doc(
        filename="shared.md",
        is_demo=True,
        created_at=t1,
        indexes=[demo_idx],
    )
    user_shared = _make_doc(
        filename="shared.md",
        is_demo=False,
        created_at=t3,
        indexes=[_make_index(status="ready", created_at=t3)],
    )
    assert _resolve_case_document_and_index(
        [user_shared, demo_doc],
        {"filename": "shared.md"},
    ) == (demo_doc, demo_idx)

    assert (
        _resolve_case_document_and_index([failed_upload], {"filename": "user-manual.pdf"}) is None
    )
