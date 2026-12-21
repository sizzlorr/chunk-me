"""Shared strictly typed fixtures, SSE parser, and stubs for Arena unit tests."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.db.models import ArenaRun
from chunk_me.schemas.retrieval import RetrievalTelemetry, RetrievedChunk, RetrieveResponse
from chunk_me.services.llm.base import LLMStreamEvent
from chunk_me.services.retrieval import IndexNotFoundError


def parse_sse_frames(raw_sse: str) -> list[tuple[str, dict[str, Any]]]:
    """Parse raw SSE wire format into (event_name, json_payload) pairs."""
    frames: list[tuple[str, dict[str, Any]]] = []
    for block in raw_sse.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = ""
        data_line = "{}"
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_line = line.split(":", 1)[1].strip()
        frames.append((event_name, json.loads(data_line)))
    return frames


def sample_chunk(chunk_index: int = 0, text: str = "Hybrid RRF chunk.") -> RetrievedChunk:
    """Build a minimal RetrievedChunk fixture for Arena tests."""
    cid = uuid4()
    return RetrievedChunk(
        chunk_id=cid,
        source_chunk_id=cid,
        chunk_level="standard",
        chunk_index=chunk_index,
        content=text,
        token_count=6,
        page_number=1,
        section_path="Overview",
        dense_score=0.91,
        sparse_score=0.45,
        rrf_score=0.032,
        rerank_score=0.96,
        raw_rank=1,
        final_rank=1,
    )


def sample_retrieval_response(doc_id: UUID, index_id: UUID, strategy: str) -> RetrieveResponse:
    """Build a minimal RetrieveResponse fixture for Arena tests."""
    return RetrieveResponse(
        document_id=doc_id,
        index_id=index_id,
        query="What is RRF?",
        chunks=[sample_chunk(0, f"Evidence from {strategy} index.")],
        telemetry=RetrievalTelemetry(
            embed_ms=5.0,
            db_search_ms=8.0,
            rerank_ms=10.0,
            total_ms=23.0,
            dense_candidates=5,
            sparse_candidates=3,
            fused_candidates=6,
            hydrated_candidates=6,
            reranker_enabled=True,
            strategy=strategy,
        ),
    )


class FakeRetrievalService:
    """Stub retrieval service returning pre-seeded RetrieveResponse values by index ID."""

    def __init__(self, responses_by_index: dict[UUID, RetrieveResponse]) -> None:
        self._responses_by_index = responses_by_index
        self.calls: list[UUID] = []

    async def ensure_index_ready(
        self,
        _session: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        session_id: str | None,
    ) -> None:
        _ = (document_id, session_id)
        if index_id not in self._responses_by_index:
            raise IndexNotFoundError("Missing index")

    async def retrieve(
        self,
        _session: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        query: str,
        top_k: int = 5,
        use_reranker: bool = True,
        rrf_k: int = 60,
        session_id: str | None = None,
        **_extra: object,
    ) -> RetrieveResponse:
        _ = (document_id, query, top_k, use_reranker, rrf_k, session_id)
        self.calls.append(index_id)
        await asyncio.sleep(0.005)
        return self._responses_by_index[index_id]


class FakeStreamingProvider:
    """Stub streaming LLM provider yielding scripted deltas or raising scripted errors."""

    def __init__(self, script_by_model: dict[str, list[str | Exception]]) -> None:
        self._script_by_model = script_by_model

    async def stream(
        self,
        *,
        prompt: str,
        system_prompt: str,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> AsyncIterator[LLMStreamEvent]:
        _ = (prompt, system_prompt, temperature, max_tokens)
        steps = self._script_by_model[model]
        for item in steps:
            await asyncio.sleep(0.005)
            if isinstance(item, Exception):
                raise item
            yield LLMStreamEvent(delta=item)
        yield LLMStreamEvent(
            is_final=True, input_tokens=100, output_tokens=20, finish_reason="stop"
        )


class RecordingSession:
    """In-memory async session stub capturing added ArenaRun rows."""

    def __init__(self, saved_runs: list[ArenaRun]) -> None:
        self._saved_runs = saved_runs

    def add(self, obj: Any) -> None:
        if isinstance(obj, ArenaRun):
            self._saved_runs.append(obj)

    async def commit(self) -> None:
        return None


def make_recording_session_factory(saved_runs: list[ArenaRun]) -> Any:
    """Build an async context-manager session factory backed by RecordingSession."""

    @asynccontextmanager
    async def _ctx() -> AsyncIterator[Any]:
        yield RecordingSession(saved_runs)

    return _ctx
