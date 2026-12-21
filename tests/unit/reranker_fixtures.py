"""Shared strictly typed fakes and tracing spies for reranker unit/integration tests."""

import asyncio
from typing import Any

from pydantic import BaseModel

from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle
from chunk_me.services.llm.base import LLMResult


class FakeLLMProvider:
    """Stub LLM provider recording calls and concurrency peaks for listwise reranking."""

    def __init__(
        self,
        *,
        ranked_ids: list[str] | None = None,
        delay_seconds: float = 0.0,
        error: Exception | None = None,
        input_tokens: int = 120,
        output_tokens: int = 24,
    ) -> None:
        self._ranked_ids = ranked_ids
        self._delay_seconds = delay_seconds
        self._error = error
        self._input_tokens = input_tokens
        self._output_tokens = output_tokens
        self.calls: list[dict[str, Any]] = []
        self.active_concurrency = 0
        self.max_seen_concurrency = 0

    async def generate_structured[T: BaseModel](
        self,
        *,
        prompt: str,
        system_prompt: str,
        response_model: type[T],
        model: str | None = None,
        temperature: float = 0.0,
    ) -> LLMResult[T]:
        self.calls.append(
            {
                "prompt": prompt,
                "system_prompt": system_prompt,
                "model": model,
                "temperature": temperature,
            }
        )
        self.active_concurrency += 1
        self.max_seen_concurrency = max(self.max_seen_concurrency, self.active_concurrency)
        try:
            if self._delay_seconds > 0:
                await asyncio.sleep(self._delay_seconds)
            if self._error is not None:
                raise self._error
            parsed = response_model.model_validate({"ranked_ids": self._ranked_ids or []})
            return LLMResult(
                parsed=parsed,
                raw_text=parsed.model_dump_json(),
                model=model or "gemini-3.5-flash-lite",
                input_tokens=self._input_tokens,
                output_tokens=self._output_tokens,
            )
        finally:
            self.active_concurrency -= 1


class RecordingSpan(SpanHandle):
    """In-memory span spy recording updates and end calls."""

    def __init__(self, name: str, model: str, input_data: Any, metadata: Any) -> None:
        super().__init__(None)
        self.name = name
        self.model = model
        self.input_data = input_data
        self.metadata = metadata
        self.updates: list[dict[str, Any]] = []
        self.ended = False

    def update(self, **kwargs: Any) -> None:
        self.updates.append(kwargs)

    def end(self) -> None:
        self.ended = True


class RecordingTrace(TraceHandle):
    """In-memory trace spy capturing generation spans and updates."""

    def __init__(self) -> None:
        super().__init__(None, None)
        self.generations: list[RecordingSpan] = []
        self.updates: list[dict[str, Any]] = []
        self.ended = False

    def start_generation(
        self,
        name: str,
        *,
        model: str,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
    ) -> SpanHandle:
        span = RecordingSpan(name, model, input_data, metadata)
        self.generations.append(span)
        return span

    def update(self, **kwargs: Any) -> None:
        self.updates.append(kwargs)

    def end(self) -> None:
        self.ended = True


class SpyObservability(ObservabilityClient):
    """ObservabilityClient spy collecting standalone traces."""

    def __init__(self) -> None:
        super().__init__(None)
        self.traces: list[RecordingTrace] = []

    @property
    def enabled(self) -> bool:
        return True

    def start_trace(
        self,
        *,
        name: str,
        session_id: str | None = None,
        user_id: str | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        input_data: Any = None,
    ) -> TraceHandle:
        _ = (name, session_id, user_id, tags, metadata, input_data)
        trace = RecordingTrace()
        self.traces.append(trace)
        return trace


class DummyEmbeddingProvider:
    """Minimal 768-dim embedding provider stub for retrieval tests."""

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
