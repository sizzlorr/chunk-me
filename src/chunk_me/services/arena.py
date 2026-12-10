"""Dual-mode parallel Arena service with multiplexed asyncio.TaskGroup SSE streaming."""

import asyncio
import contextlib
import json
import time
from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chunk_me.core.logging import get_logger
from chunk_me.db.models import ArenaRun, Document
from chunk_me.schemas.arena import (
    ArenaRetrySideRequest,
    ArenaSide,
    ArenaStreamRequest,
    RetrievalSnapshot,
    SideMetrics,
)
from chunk_me.schemas.retrieval import RetrievedChunk, RetrieveResponse
from chunk_me.services.chunkers.base import count_tokens
from chunk_me.services.llm.base import StreamingLLMProvider
from chunk_me.services.llm.catalog import calculate_cost_usd, get_model_spec
from chunk_me.services.retrieval import HybridRetrievalService

_RAG_SYSTEM_PROMPT = (
    "You are a precise technical RAG assistant inside the ChunkMe Arena workbench. "
    "Answer the user's question strictly using the numbered context passages below. "
    "Every factual claim MUST include inline numeric citations like [1] or [2] matching "
    "the passage numbers. Never invent citation numbers outside the provided range. "
    "If the context does not contain enough information to answer, state clearly what is missing."
)


def format_sse_event(event: str, data: dict[str, object]) -> str:
    """Serialize a named SSE frame with compact JSON payload."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def build_grounded_rag_prompt(
    query: str,
    chunks: Sequence[RetrievedChunk],
) -> tuple[str, str]:
    """Build ``(system_prompt, user_prompt)`` with numbered ``[n]`` context passages."""
    if not chunks:
        context_block = "(No matching passages were retrieved from the document.)"
    else:
        formatted_passages: list[str] = []
        for idx, chunk in enumerate(chunks, start=1):
            meta_parts: list[str] = []
            if chunk.page_number is not None:
                meta_parts.append(f"Page {chunk.page_number}")
            if chunk.section_path:
                meta_parts.append(f"Section {chunk.section_path}")
            meta_label = " | ".join(meta_parts) if meta_parts else "Excerpt"
            formatted_passages.append(f"[{idx}] ({meta_label})\n{chunk.content}")
        context_block = "\n\n".join(formatted_passages)

    user_prompt = f"Context Passages:\n{context_block}\n\nQuestion:\n{query}"
    return _RAG_SYSTEM_PROMPT, user_prompt


def _snapshot_payload(result: RetrieveResponse) -> dict[str, object]:
    return RetrievalSnapshot(
        chunks=result.chunks,
        telemetry=result.telemetry,
    ).model_dump(mode="json")


class ArenaRunNotFoundError(LookupError):
    """Raised when an Arena run does not exist or is outside the caller's session."""


class ArenaService:
    """Runs parallel Model A vs B or Strategy A vs B comparisons over a single SSE stream."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        retrieval_service: HybridRetrievalService,
        providers: Mapping[str, StreamingLLMProvider],
        llm_concurrency: int = 6,
    ) -> None:
        self._session_factory = session_factory
        self._retrieval_service = retrieval_service
        self._providers = providers
        self._semaphore = asyncio.Semaphore(max(1, llm_concurrency))
        self._logger = get_logger(__name__)

    async def validate_indexes(
        self,
        session: AsyncSession,
        *,
        request: ArenaStreamRequest,
        session_id: str,
    ) -> None:
        """Ensure target document indexes exist, are accessible, and are ``ready``."""
        await self._retrieval_service.ensure_index_ready(
            session,
            document_id=request.document_id,
            index_id=request.index_a_id,
            session_id=session_id,
        )
        if request.mode == "strategy_comparison" and request.index_b_id is not None:
            await self._retrieval_service.ensure_index_ready(
                session,
                document_id=request.document_id,
                index_id=request.index_b_id,
                session_id=session_id,
            )

    async def _retrieve_for_index(
        self,
        *,
        document_id: UUID,
        index_id: UUID,
        request: ArenaStreamRequest,
        session_id: str,
    ) -> RetrieveResponse:
        async with self._session_factory() as session:
            return await self._retrieval_service.retrieve(
                session,
                document_id=document_id,
                index_id=index_id,
                query=request.query,
                top_k=request.top_k,
                use_reranker=request.use_reranker,
                rrf_k=request.rrf_k,
                session_id=session_id,
            )

    async def load_accessible_run(
        self,
        session: AsyncSession,
        *,
        run_id: UUID,
        session_id: str,
    ) -> ArenaRun:
        """Load an ``ArenaRun`` owned by ``session_id`` on an accessible document."""
        stmt = (
            select(ArenaRun)
            .join(Document, ArenaRun.document_id == Document.id)
            .where(
                ArenaRun.id == run_id,
                ArenaRun.session_id == session_id,
                Document.is_demo.is_(True) | (Document.session_id == session_id),
            )
        )
        run = await session.scalar(stmt)
        if run is None:
            raise ArenaRunNotFoundError(f"Arena run {run_id} was not found.")
        return run

    async def _stream_side(
        self,
        *,
        side: ArenaSide,
        model_id: str,
        query: str,
        temperature: float,
        chunks: Sequence[RetrievedChunk],
        queue: asyncio.Queue[tuple[str, dict[str, object]] | None],
    ) -> tuple[str, SideMetrics]:
        system_prompt, user_prompt = build_grounded_rag_prompt(query, chunks)
        started = time.perf_counter()
        ttft_ms: float | None = None
        parts: list[str] = []
        input_tokens = 0
        output_tokens = 0
        error_message: str | None = None

        try:
            spec = get_model_spec(model_id)
            if spec is None:
                raise ValueError(f"Unsupported model '{model_id}'.")
            provider = self._providers.get(spec.provider)
            if provider is None:
                raise RuntimeError(f"Provider '{spec.provider}' is not configured.")

            async with self._semaphore:
                async for event in provider.stream(
                    prompt=user_prompt,
                    system_prompt=system_prompt,
                    model=model_id,
                    temperature=temperature,
                ):
                    if event.delta:
                        if ttft_ms is None:
                            ttft_ms = round((time.perf_counter() - started) * 1000.0, 2)
                        parts.append(event.delta)
                        await queue.put(("delta", {"side": side, "text": event.delta}))
                    if event.is_final:
                        if event.input_tokens is not None:
                            input_tokens = event.input_tokens
                        if event.output_tokens is not None:
                            output_tokens = event.output_tokens
        except Exception as exc:
            # Isolate failures to the failing side so TaskGroup lets the sibling side complete.
            error_message = str(exc)
            await queue.put(("error", {"side": side, "message": error_message}))

        full_text = "".join(parts)
        total_ms = round((time.perf_counter() - started) * 1000.0, 2)
        if error_message is not None and not full_text:
            input_tokens = 0
            output_tokens = 0
        else:
            if input_tokens == 0:
                input_tokens = count_tokens(system_prompt) + count_tokens(user_prompt)
            if output_tokens == 0 and full_text:
                output_tokens = count_tokens(full_text)

        cost_usd = calculate_cost_usd(
            model_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        metrics = SideMetrics(
            side=side,
            model=model_id,
            ttft_ms=ttft_ms,
            total_ms=total_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            error=error_message,
        )
        await queue.put(("metrics", metrics.model_dump(mode="json")))
        return full_text, metrics

    async def stream_run(
        self,
        request: ArenaStreamRequest,
        *,
        session_id: str,
    ) -> AsyncIterator[str]:
        """Execute retrieval + concurrent Side A/B streaming and persist the ``ArenaRun``."""
        run_id = uuid4()
        created_at = datetime.now(tz=UTC)
        yield format_sse_event(
            "run_started",
            {
                "run_id": str(run_id),
                "mode": request.mode,
                "created_at": created_at.isoformat(),
            },
        )

        try:
            if request.mode == "model_comparison":
                retrieval_a = await self._retrieve_for_index(
                    document_id=request.document_id,
                    index_id=request.index_a_id,
                    request=request,
                    session_id=session_id,
                )
                retrieval_b: RetrieveResponse | None = None
                snapshot_a = _snapshot_payload(retrieval_a)
                snapshot_b: dict[str, object] | None = None
                yield format_sse_event("retrieval", {"side": "shared", **snapshot_a})
                chunks_a = retrieval_a.chunks
                chunks_b = retrieval_a.chunks
            else:
                assert request.index_b_id is not None
                async with asyncio.TaskGroup() as ret_tg:
                    ret_task_a = ret_tg.create_task(
                        self._retrieve_for_index(
                            document_id=request.document_id,
                            index_id=request.index_a_id,
                            request=request,
                            session_id=session_id,
                        )
                    )
                    ret_task_b = ret_tg.create_task(
                        self._retrieve_for_index(
                            document_id=request.document_id,
                            index_id=request.index_b_id,
                            request=request,
                            session_id=session_id,
                        )
                    )
                retrieval_a = ret_task_a.result()
                retrieval_b = ret_task_b.result()
                snapshot_a = _snapshot_payload(retrieval_a)
                snapshot_b = _snapshot_payload(retrieval_b)
                yield format_sse_event("retrieval", {"side": "a", **snapshot_a})
                yield format_sse_event("retrieval", {"side": "b", **snapshot_b})
                chunks_a = retrieval_a.chunks
                chunks_b = retrieval_b.chunks
        except Exception as exc:
            yield format_sse_event("error", {"side": "global", "message": str(exc)})
            yield format_sse_event("done", {"run_id": str(run_id)})
            return

        model_a = request.model_a
        model_b = request.model_b or request.model_a
        queue: asyncio.Queue[tuple[str, dict[str, object]] | None] = asyncio.Queue(maxsize=256)

        async def _coordinate() -> None:
            try:
                async with asyncio.TaskGroup() as tg:
                    task_a = tg.create_task(
                        self._stream_side(
                            side="a",
                            model_id=model_a,
                            query=request.query,
                            temperature=request.temperature,
                            chunks=chunks_a,
                            queue=queue,
                        )
                    )
                    task_b = tg.create_task(
                        self._stream_side(
                            side="b",
                            model_id=model_b,
                            query=request.query,
                            temperature=request.temperature,
                            chunks=chunks_b,
                            queue=queue,
                        )
                    )

                response_a, metrics_a = task_a.result()
                response_b, metrics_b = task_b.result()
                await queue.put(("streams_done", {"run_id": str(run_id)}))

                await self._persist_run(
                    run_id=run_id,
                    session_id=session_id,
                    request=request,
                    model_a=model_a,
                    model_b=model_b,
                    snapshot_a=snapshot_a,
                    snapshot_b=snapshot_b,
                    response_a=response_a,
                    response_b=response_b,
                    metrics_a=metrics_a,
                    metrics_b=metrics_b,
                    created_at=created_at,
                )
                await queue.put(("done", {"run_id": str(run_id)}))
            finally:
                await queue.put(None)

        coordinator_task = asyncio.create_task(_coordinate())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                event_name, payload = item
                yield format_sse_event(event_name, payload)
        finally:
            if not coordinator_task.done():
                coordinator_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await coordinator_task

    async def stream_retry_side(
        self,
        *,
        run_id: UUID,
        request: ArenaRetrySideRequest,
        session_id: str,
    ) -> AsyncIterator[str]:
        """Re-run LLM generation for one side of an existing ``ArenaRun`` using stored chunks."""
        async with self._session_factory() as session:
            run = await self.load_accessible_run(
                session,
                run_id=run_id,
                session_id=session_id,
            )
            query = run.query
            raw_snapshot = (
                run.retrieval_b
                if request.side == "b"
                and run.mode == "strategy_comparison"
                and run.retrieval_b is not None
                else run.retrieval_a
            )
            snapshot = RetrievalSnapshot.model_validate(raw_snapshot)
            model_id = request.model or (run.model_a if request.side == "a" else run.model_b)

        queue: asyncio.Queue[tuple[str, dict[str, object]] | None] = asyncio.Queue(maxsize=128)

        async def _run_retry() -> None:
            try:
                full_text, metrics = await self._stream_side(
                    side=request.side,
                    model_id=model_id,
                    query=query,
                    temperature=request.temperature,
                    chunks=snapshot.chunks,
                    queue=queue,
                )
                await self._update_run_side(
                    run_id=run_id,
                    session_id=session_id,
                    side=request.side,
                    model_id=model_id,
                    response_text=full_text,
                    metrics=metrics,
                )
                await queue.put(("done", {"run_id": str(run_id), "side": request.side}))
            finally:
                await queue.put(None)

        task = asyncio.create_task(_run_retry())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                event_name, payload = item
                yield format_sse_event(event_name, payload)
        finally:
            if not task.done():
                task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _update_run_side(
        self,
        *,
        run_id: UUID,
        session_id: str,
        side: ArenaSide,
        model_id: str,
        response_text: str,
        metrics: SideMetrics,
    ) -> None:
        try:
            async with self._session_factory() as session:
                run = await self.load_accessible_run(
                    session,
                    run_id=run_id,
                    session_id=session_id,
                )
                if side == "a":
                    run.model_a = model_id
                    run.response_a = response_text
                    run.metrics_a = metrics.model_dump(mode="json")
                else:
                    run.model_b = model_id
                    run.response_b = response_text
                    run.metrics_b = metrics.model_dump(mode="json")
                await session.commit()
        except Exception as exc:
            self._logger.exception(
                "arena_run_side_update_failed",
                run_id=str(run_id),
                side=side,
                error=str(exc),
            )

    async def _persist_run(
        self,
        *,
        run_id: UUID,
        session_id: str,
        request: ArenaStreamRequest,
        model_a: str,
        model_b: str,
        snapshot_a: dict[str, object],
        snapshot_b: dict[str, object] | None,
        response_a: str,
        response_b: str,
        metrics_a: SideMetrics,
        metrics_b: SideMetrics,
        created_at: datetime,
    ) -> None:
        try:
            async with self._session_factory() as session:
                session.add(
                    ArenaRun(
                        id=run_id,
                        session_id=session_id,
                        document_id=request.document_id,
                        mode=request.mode,
                        query=request.query,
                        index_a_id=request.index_a_id,
                        index_b_id=request.index_b_id,
                        model_a=model_a,
                        model_b=model_b,
                        retrieval_a=snapshot_a,
                        retrieval_b=snapshot_b,
                        response_a=response_a,
                        response_b=response_b,
                        metrics_a=metrics_a.model_dump(mode="json"),
                        metrics_b=metrics_b.model_dump(mode="json"),
                        eval_result=None,
                        created_at=created_at,
                    )
                )
                await session.commit()
        except Exception as exc:
            self._logger.exception(
                "arena_run_persist_failed",
                run_id=str(run_id),
                error=str(exc),
            )
