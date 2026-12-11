"""Dual-mode parallel Arena service with multiplexed asyncio.TaskGroup SSE streaming."""

import asyncio
import contextlib
import json
import time
from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import UTC, datetime
from typing import cast
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chunk_me.core.budget import DailyBudgetTracker
from chunk_me.core.logging import get_logger
from chunk_me.db.models import ArenaRun, Document
from chunk_me.observability import ObservabilityClient, TraceHandle
from chunk_me.schemas.arena import (
    ArenaMode,
    ArenaRetrySideRequest,
    ArenaSide,
    ArenaStreamRequest,
    RetrievalSnapshot,
    SideMetrics,
)
from chunk_me.schemas.evals import ArenaEvalResult
from chunk_me.schemas.retrieval import RetrievedChunk, RetrieveResponse
from chunk_me.services.chunkers.base import count_tokens
from chunk_me.services.evaluator import ArenaEvaluator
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
        evaluator: ArenaEvaluator | None = None,
        observability: ObservabilityClient | None = None,
        budget_tracker: DailyBudgetTracker | None = None,
        llm_concurrency: int = 6,
    ) -> None:
        self._session_factory = session_factory
        self._retrieval_service = retrieval_service
        self._providers = providers
        self._evaluator = evaluator
        self._observability = observability or ObservabilityClient.noop()
        self._budget_tracker = budget_tracker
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
        trace: TraceHandle | None = None,
    ) -> tuple[str, SideMetrics]:
        system_prompt, user_prompt = build_grounded_rag_prompt(query, chunks)
        started = time.perf_counter()
        ttft_ms: float | None = None
        parts: list[str] = []
        input_tokens = 0
        output_tokens = 0
        error_message: str | None = None
        gen_span = (
            trace.start_generation(
                f"generation_{side}",
                model=model_id,
                input_data={"query": query, "chunk_count": len(chunks)},
                metadata={"side": side, "temperature": temperature},
            )
            if trace is not None
            else None
        )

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
        if self._budget_tracker is not None and cost_usd > 0.0:
            await self._budget_tracker.record_spend(cost_usd)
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
        if gen_span is not None:
            gen_span.update(
                output=full_text if error_message is None else None,
                usage_details={"input": input_tokens, "output": output_tokens},
                cost_details={"total": cost_usd},
                metadata={"ttft_ms": ttft_ms, "total_ms": total_ms},
                level="ERROR" if error_message is not None else "DEFAULT",
                status_message=error_message,
            )
            gen_span.end()
        await queue.put(("metrics", metrics.model_dump(mode="json")))
        return full_text, metrics

    async def _evaluate_and_score(
        self,
        *,
        trace: TraceHandle,
        query: str,
        mode: ArenaMode,
        chunks_a: Sequence[RetrievedChunk],
        chunks_b: Sequence[RetrievedChunk],
        response_a: str,
        response_b: str,
        error_a: str | None,
        error_b: str | None,
        judge_model: str | None = None,
    ) -> ArenaEvalResult | None:
        if self._evaluator is None:
            return None

        active_judge = judge_model or self._evaluator.judge_model
        judge_span = trace.start_span(
            "llm_judge",
            input_data={"query": query, "mode": mode},
            metadata={"judge_model": active_judge},
        )
        eval_result = await self._evaluator.evaluate_run(
            query=query,
            mode=mode,
            chunks_a=chunks_a,
            chunks_b=chunks_b,
            response_a=response_a,
            response_b=response_b,
            error_a=error_a,
            error_b=error_b,
            judge_model=active_judge,
        )
        judge_span.update(
            output=eval_result.model_dump(mode="json"),
            metadata={"eval_ms": eval_result.eval_ms, "used_fallback": eval_result.used_fallback},
        )
        judge_span.end()

        trace.score(name="faithfulness_a", value=eval_result.side_a.faithfulness)
        trace.score(name="faithfulness_b", value=eval_result.side_b.faithfulness)
        trace.score(name="relevancy_a", value=eval_result.side_a.answer_relevancy)
        trace.score(name="relevancy_b", value=eval_result.side_b.answer_relevancy)
        trace.score(name="citation_accuracy_a", value=eval_result.side_a.citation_accuracy)
        trace.score(name="citation_accuracy_b", value=eval_result.side_b.citation_accuracy)
        trace.score(
            name="winner",
            value=eval_result.winner,
            data_type="CATEGORICAL",
            comment=eval_result.reasoning,
        )
        return eval_result

    async def stream_run(
        self,
        request: ArenaStreamRequest,
        *,
        session_id: str,
    ) -> AsyncIterator[str]:
        """Execute retrieval + concurrent Side A/B streaming and persist the ``ArenaRun``."""
        run_id = uuid4()
        created_at = datetime.now(tz=UTC)
        trace = self._observability.start_trace(
            name="arena_run",
            session_id=session_id,
            tags=["arena", request.mode],
            metadata={
                "run_id": str(run_id),
                "document_id": str(request.document_id),
                "mode": request.mode,
                "model_a": request.model_a,
                "model_b": request.model_b or request.model_a,
                "use_reranker": request.use_reranker,
            },
            input_data={"query": request.query, "mode": request.mode},
        )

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
                ret_span = trace.start_span(
                    "retrieval_shared",
                    input_data={"query": request.query, "top_k": request.top_k},
                    metadata={"index_id": str(request.index_a_id)},
                )
                try:
                    retrieval_a = await self._retrieve_for_index(
                        document_id=request.document_id,
                        index_id=request.index_a_id,
                        request=request,
                        session_id=session_id,
                    )
                    ret_span.update(
                        output={"chunk_count": len(retrieval_a.chunks)},
                        metadata=retrieval_a.telemetry.model_dump(mode="json"),
                    )
                finally:
                    ret_span.end()

                retrieval_b: RetrieveResponse | None = None
                snapshot_a = _snapshot_payload(retrieval_a)
                snapshot_b: dict[str, object] | None = None
                yield format_sse_event("retrieval", {"side": "shared", **snapshot_a})
                chunks_a = retrieval_a.chunks
                chunks_b = retrieval_a.chunks
            else:
                assert request.index_b_id is not None
                ret_span_a = trace.start_span(
                    "retrieval_a",
                    input_data={"query": request.query, "top_k": request.top_k},
                    metadata={"index_id": str(request.index_a_id)},
                )
                ret_span_b = trace.start_span(
                    "retrieval_b",
                    input_data={"query": request.query, "top_k": request.top_k},
                    metadata={"index_id": str(request.index_b_id)},
                )
                try:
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
                    ret_span_a.update(
                        output={"chunk_count": len(retrieval_a.chunks)},
                        metadata=retrieval_a.telemetry.model_dump(mode="json"),
                    )
                    ret_span_b.update(
                        output={"chunk_count": len(retrieval_b.chunks)},
                        metadata=retrieval_b.telemetry.model_dump(mode="json"),
                    )
                finally:
                    ret_span_a.end()
                    ret_span_b.end()

                snapshot_a = _snapshot_payload(retrieval_a)
                snapshot_b = _snapshot_payload(retrieval_b)
                yield format_sse_event("retrieval", {"side": "a", **snapshot_a})
                yield format_sse_event("retrieval", {"side": "b", **snapshot_b})
                chunks_a = retrieval_a.chunks
                chunks_b = retrieval_b.chunks
        except Exception as exc:
            trace.update(level="ERROR", status_message=str(exc))
            trace.end()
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
                            trace=trace,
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
                            trace=trace,
                        )
                    )

                response_a, metrics_a = task_a.result()
                response_b, metrics_b = task_b.result()
                await queue.put(("streams_done", {"run_id": str(run_id)}))

                eval_result = await self._evaluate_and_score(
                    trace=trace,
                    query=request.query,
                    mode=request.mode,
                    chunks_a=chunks_a,
                    chunks_b=chunks_b,
                    response_a=response_a,
                    response_b=response_b,
                    error_a=metrics_a.error,
                    error_b=metrics_b.error,
                    judge_model=request.judge_model,
                )
                if eval_result is not None:
                    await queue.put(("eval_result", eval_result.model_dump(mode="json")))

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
                    eval_result=eval_result,
                    langfuse_trace_id=trace.trace_id,
                    created_at=created_at,
                )
                trace.update(
                    output={
                        "winner": eval_result.winner if eval_result is not None else None,
                        "total_ms_a": metrics_a.total_ms,
                        "total_ms_b": metrics_b.total_ms,
                    }
                )
                await queue.put(("done", {"run_id": str(run_id)}))
            finally:
                trace.end()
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
            mode = cast(ArenaMode, run.mode)
            snapshot_a = RetrievalSnapshot.model_validate(run.retrieval_a)
            snapshot_b = (
                RetrievalSnapshot.model_validate(run.retrieval_b)
                if run.mode == "strategy_comparison" and run.retrieval_b is not None
                else snapshot_a
            )
            snapshot = snapshot_b if request.side == "b" else snapshot_a
            model_id = request.model or (run.model_a if request.side == "a" else run.model_b)

        trace = self._observability.start_trace(
            name="arena_retry_side",
            session_id=session_id,
            tags=["arena", "retry", request.side],
            metadata={"run_id": str(run_id), "side": request.side, "model": model_id},
            input_data={"query": query, "side": request.side},
        )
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
                    trace=trace,
                )
                eval_result: ArenaEvalResult | None = None
                if self._evaluator is not None:
                    refreshed = await self._update_run_side(
                        run_id=run_id,
                        session_id=session_id,
                        side=request.side,
                        model_id=model_id,
                        response_text=full_text,
                        metrics=metrics,
                        return_run=True,
                    )
                    if refreshed is not None:
                        metrics_a_obj = SideMetrics.model_validate(refreshed.metrics_a)
                        metrics_b_obj = SideMetrics.model_validate(refreshed.metrics_b)
                        eval_result = await self._evaluate_and_score(
                            trace=trace,
                            query=query,
                            mode=mode,
                            chunks_a=snapshot_a.chunks,
                            chunks_b=snapshot_b.chunks,
                            response_a=refreshed.response_a,
                            response_b=refreshed.response_b,
                            error_a=metrics_a_obj.error,
                            error_b=metrics_b_obj.error,
                            judge_model=request.judge_model,
                        )
                        if eval_result is not None:
                            await self._update_run_eval(
                                run_id=run_id,
                                session_id=session_id,
                                eval_result=eval_result,
                            )
                            await queue.put(("eval_result", eval_result.model_dump(mode="json")))
                else:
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
                trace.end()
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
        return_run: bool = False,
    ) -> ArenaRun | None:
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
                return run if return_run else None
        except Exception as exc:
            self._logger.exception(
                "arena_run_side_update_failed",
                run_id=str(run_id),
                side=side,
                error=str(exc),
            )
            return None

    async def _update_run_eval(
        self,
        *,
        run_id: UUID,
        session_id: str,
        eval_result: ArenaEvalResult,
    ) -> None:
        try:
            async with self._session_factory() as session:
                run = await self.load_accessible_run(
                    session,
                    run_id=run_id,
                    session_id=session_id,
                )
                run.eval_result = eval_result.model_dump(mode="json")
                await session.commit()
        except Exception as exc:
            self._logger.exception(
                "arena_run_eval_update_failed",
                run_id=str(run_id),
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
        eval_result: ArenaEvalResult | None,
        langfuse_trace_id: str | None,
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
                        eval_result=(
                            eval_result.model_dump(mode="json") if eval_result is not None else None
                        ),
                        langfuse_trace_id=langfuse_trace_id,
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
