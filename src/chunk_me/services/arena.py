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

from chunk_me.core.budget import BudgetReservation, DailyBudgetTracker
from chunk_me.core.logging import get_logger
from chunk_me.db.models import ArenaRun, Document
from chunk_me.observability import ObservabilityClient, SpanHandle, TraceHandle
from chunk_me.schemas.arena import (
    ArenaMode,
    ArenaRetrySideRequest,
    ArenaSide,
    ArenaStreamRequest,
    ContextOrder,
    RetrievalSnapshot,
    SideMetrics,
    SidePipelineConfig,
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

_RAG_STANDARD_SYSTEM_PROMPT = (
    "You are a precise technical RAG assistant inside the ChunkMe Arena workbench. "
    "Answer the user's question strictly using the context passages below. "
    "Be clear, concise, and faithful to the provided text. "
    "If the context does not contain enough information to answer, state clearly what is missing."
)


def format_sse_event(event: str, data: dict[str, object]) -> str:
    """Serialize a named SSE frame with compact JSON payload."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def order_chunks_for_context(
    chunks: Sequence[RetrievedChunk],
    order: ContextOrder = "relevance",
) -> list[RetrievedChunk]:
    """Reorder retrieved chunks for prompt injection without changing underlying scores."""
    items = list(chunks)
    if order == "document_order":
        return sorted(
            items,
            key=lambda c: (c.page_number if c.page_number is not None else 0, c.chunk_index),
        )
    if order == "lost_in_middle":
        front = items[0::2]
        back = list(reversed(items[1::2]))
        return [*front, *back]
    return items


def build_grounded_rag_prompt(
    query: str,
    chunks: Sequence[RetrievedChunk],
    *,
    strict_citations: bool = True,
    include_metadata_headers: bool = True,
) -> tuple[str, str]:
    """Build ``(system_prompt, user_prompt)`` from ordered context passages."""
    system_prompt = _RAG_SYSTEM_PROMPT if strict_citations else _RAG_STANDARD_SYSTEM_PROMPT
    if not chunks:
        context_block = "(No matching passages were retrieved from the document.)"
    else:
        formatted_passages: list[str] = []
        for idx, chunk in enumerate(chunks, start=1):
            if include_metadata_headers:
                meta_parts: list[str] = []
                if chunk.page_number is not None:
                    meta_parts.append(f"Page {chunk.page_number}")
                if chunk.section_path:
                    meta_parts.append(f"Section {chunk.section_path}")
                meta_label = " | ".join(meta_parts) if meta_parts else "Excerpt"
                formatted_passages.append(f"[{idx}] ({meta_label})\n{chunk.content}")
            else:
                formatted_passages.append(f"[{idx}]\n{chunk.content}")
        context_block = "\n\n".join(formatted_passages)

    user_prompt = f"Context Passages:\n{context_block}\n\nQuestion:\n{query}"
    return system_prompt, user_prompt


def _snapshot_payload(result: RetrieveResponse) -> dict[str, object]:
    return RetrievalSnapshot(
        chunks=result.chunks,
        near_miss_chunks=result.near_miss_chunks,
        telemetry=result.telemetry,
    ).model_dump(mode="json")


def _retrieval_trace_output(result: RetrieveResponse) -> dict[str, object]:
    return {
        "chunk_count": len(result.chunks),
        "near_miss_count": len(result.near_miss_chunks),
        "telemetry": result.telemetry.model_dump(mode="json"),
        "chunks": [c.model_dump(mode="json") for c in result.chunks],
        "near_miss_chunks": [c.model_dump(mode="json") for c in result.near_miss_chunks],
    }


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
        if request.index_b_id is not None and request.index_b_id != request.index_a_id:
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
        query: str,
        side_config: SidePipelineConfig,
        session_id: str,
    ) -> RetrieveResponse:
        async with self._session_factory() as session:
            result = await self._retrieval_service.retrieve(
                session,
                document_id=document_id,
                index_id=index_id,
                query=query,
                top_k=side_config.top_k,
                use_reranker=side_config.use_reranker,
                rrf_k=side_config.rrf_k,
                retrieval_mode=side_config.retrieval_mode,
                dense_weight=side_config.dense_weight,
                sparse_weight=side_config.sparse_weight,
                hydrate_parents=side_config.hydrate_parents,
                rerank_target=side_config.rerank_target,
                fts_mode=side_config.fts_mode,
                fts_length_norm=side_config.fts_length_norm,
                candidate_multiplier=side_config.candidate_multiplier,
                min_candidates=side_config.min_candidates,
                rerank_pool_size=side_config.rerank_pool_size,
                max_context_tokens=side_config.max_context_tokens,
                session_id=session_id,
            )
        ordered_chunks = order_chunks_for_context(result.chunks, side_config.context_order)
        if ordered_chunks != result.chunks:
            return result.model_copy(update={"chunks": ordered_chunks})
        return result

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
        side_config: SidePipelineConfig,
        chunks: Sequence[RetrievedChunk],
        queue: asyncio.Queue[tuple[str, dict[str, object]] | None],
        trace: TraceHandle | None = None,
    ) -> tuple[str, SideMetrics]:
        system_prompt, user_prompt = build_grounded_rag_prompt(
            query,
            chunks,
            strict_citations=side_config.strict_citations,
            include_metadata_headers=side_config.include_metadata_headers,
        )
        started = time.perf_counter()
        ttft_ms: float | None = None
        completion_start_time: datetime | None = None
        parts: list[str] = []
        input_tokens = 0
        output_tokens = 0
        finish_reason: str | None = None
        error_message: str | None = None
        gen_span = (
            trace.start_generation(
                f"generation_{side}",
                model=model_id,
                input_data={
                    "query": query,
                    "chunk_count": len(chunks),
                    "chunk_ids": [str(c.chunk_id) for c in chunks],
                    "strict_citations": side_config.strict_citations,
                    "context_order": side_config.context_order,
                    "include_metadata_headers": side_config.include_metadata_headers,
                },
                metadata={
                    "side": side,
                    "temperature": side_config.temperature,
                    "max_tokens": side_config.max_tokens,
                },
            )
            if trace is not None
            else None
        )

        reservation: BudgetReservation | None = None
        cost_usd = 0.0
        try:
            spec = get_model_spec(model_id)
            if spec is None:
                raise ValueError(f"Unsupported model '{model_id}'.")
            provider = self._providers.get(spec.provider)
            if provider is None:
                raise RuntimeError(f"Provider '{spec.provider}' is not configured.")

            if self._budget_tracker is not None:
                est_input = count_tokens(system_prompt) + count_tokens(user_prompt)
                est_output = min(side_config.max_tokens, 1024)
                est_cost = calculate_cost_usd(
                    model_id,
                    input_tokens=est_input,
                    output_tokens=est_output,
                )
                reservation = await self._budget_tracker.reserve(est_cost)
                if not reservation.allowed:
                    error_message = (
                        "Daily global AI budget cap reached. Budget resets at 00:00 UTC."
                    )
                    await queue.put(("error", {"side": side, "message": error_message}))
                    total_ms = round((time.perf_counter() - started) * 1000.0, 2)
                    metrics = SideMetrics(
                        side=side,
                        model=model_id,
                        ttft_ms=None,
                        total_ms=total_ms,
                        input_tokens=0,
                        output_tokens=0,
                        cost_usd=0.0,
                        error=error_message,
                        finish_reason=None,
                    )
                    if gen_span is not None:
                        gen_span.update(
                            output=None,
                            usage_details={"input": 0, "output": 0, "total": 0},
                            cost_details={"total": 0.0},
                            metadata={
                                "ttft_ms": None,
                                "total_ms": total_ms,
                                "finish_reason": None,
                            },
                            level="ERROR",
                            status_message=error_message,
                        )
                        gen_span.end()
                    await queue.put(("metrics", metrics.model_dump(mode="json")))
                    return "", metrics

            async with self._semaphore:
                async for event in provider.stream(
                    prompt=user_prompt,
                    system_prompt=system_prompt,
                    model=model_id,
                    temperature=side_config.temperature,
                    max_tokens=side_config.max_tokens,
                ):
                    if event.delta:
                        if ttft_ms is None:
                            ttft_ms = round((time.perf_counter() - started) * 1000.0, 2)
                            completion_start_time = datetime.now(tz=UTC)
                        parts.append(event.delta)
                        await queue.put(("delta", {"side": side, "text": event.delta}))
                    if event.is_final:
                        if event.input_tokens is not None:
                            input_tokens = event.input_tokens
                        if event.output_tokens is not None:
                            output_tokens = event.output_tokens
                        if event.finish_reason is not None:
                            finish_reason = event.finish_reason
        except Exception as exc:
            # Isolate failures to the failing side so TaskGroup lets the sibling side complete.
            error_message = str(exc)
            await queue.put(("error", {"side": side, "message": error_message}))
        finally:
            full_text = "".join(parts)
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
            if self._budget_tracker is not None and reservation is not None and reservation.allowed:
                with contextlib.suppress(Exception):
                    await self._budget_tracker.reconcile(reservation, actual_usd=cost_usd)

        total_ms = round((time.perf_counter() - started) * 1000.0, 2)
        metrics = SideMetrics(
            side=side,
            model=model_id,
            ttft_ms=ttft_ms,
            total_ms=total_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            error=error_message,
            finish_reason=finish_reason,
        )
        if gen_span is not None:
            gen_span.update(
                output=full_text if error_message is None else None,
                completion_start_time=completion_start_time,
                usage_details={
                    "input": input_tokens,
                    "output": output_tokens,
                    "total": input_tokens + output_tokens,
                },
                cost_details={"total": cost_usd},
                metadata={
                    "ttft_ms": ttft_ms,
                    "total_ms": total_ms,
                    "finish_reason": finish_reason,
                },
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
        strict_citations_a: bool = True,
        strict_citations_b: bool = True,
        include_metadata_headers_a: bool = True,
        include_metadata_headers_b: bool = True,
        judge_model: str | None = None,
    ) -> ArenaEvalResult | None:
        if self._evaluator is None:
            return None

        active_judge = judge_model or self._evaluator.judge_model
        include_citations = strict_citations_a and strict_citations_b
        rubric = "standard" if include_citations else "no_citations"
        judge_span = trace.start_generation(
            "llm_judge",
            model=active_judge,
            input_data={
                "query": query,
                "mode": mode,
                "chunk_ids_a": [str(c.chunk_id) for c in chunks_a],
                "chunk_ids_b": [str(c.chunk_id) for c in chunks_b],
                "strict_citations": include_citations,
                "strict_citations_a": strict_citations_a,
                "strict_citations_b": strict_citations_b,
                "rubric": rubric,
            },
            metadata={"judge_model": active_judge},
        )
        eval_result, judge_usage = await self._evaluator.evaluate_run_with_usage(
            query=query,
            mode=mode,
            chunks_a=chunks_a,
            chunks_b=chunks_b,
            response_a=response_a,
            response_b=response_b,
            error_a=error_a,
            error_b=error_b,
            strict_citations_a=strict_citations_a,
            strict_citations_b=strict_citations_b,
            include_metadata_headers_a=include_metadata_headers_a,
            include_metadata_headers_b=include_metadata_headers_b,
            judge_model=active_judge,
        )
        judge_span.update(
            model=eval_result.judge_model,
            output=eval_result.model_dump(mode="json"),
            usage_details={
                "input": judge_usage.input_tokens,
                "output": judge_usage.output_tokens,
                "total": judge_usage.total_tokens,
            },
            cost_details={"total": judge_usage.cost_usd},
            metadata={
                "eval_ms": eval_result.eval_ms,
                "used_fallback": eval_result.used_fallback,
                "fallback_reason": eval_result.fallback_reason,
                "rubric": eval_result.rubric,
                "judge_calls": judge_usage.llm_calls,
            },
            level="WARNING" if eval_result.used_fallback else "DEFAULT",
            status_message=eval_result.fallback_reason if eval_result.used_fallback else None,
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
        cfg_a, cfg_b = request.resolved_configs()
        index_b_id = (
            request.index_a_id
            if request.mode == "model_comparison"
            else (request.index_b_id or request.index_a_id)
        )
        shared_retrieval = (
            request.index_a_id == index_b_id and cfg_a.retrieval_key() == cfg_b.retrieval_key()
        )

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
                "use_reranker_a": cfg_a.use_reranker,
                "use_reranker_b": cfg_b.use_reranker,
            },
            input_data={
                "query": request.query,
                "document_id": str(request.document_id),
                "mode": request.mode,
                "run_eval": request.run_eval,
                "index_a_id": str(request.index_a_id),
                "index_b_id": str(index_b_id) if request.mode != "model_comparison" else None,
                "model_a": request.model_a,
                "model_b": request.model_b or request.model_a,
                "config_a": cfg_a.model_dump(mode="json"),
                "config_b": cfg_b.model_dump(mode="json"),
            },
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
            if shared_retrieval:
                ret_span = trace.start_span(
                    "retrieval_shared",
                    input_data={
                        "query": request.query,
                        "top_k": cfg_a.top_k,
                        "retrieval_mode": cfg_a.retrieval_mode,
                        "use_reranker": cfg_a.use_reranker,
                    },
                    metadata={"index_id": str(request.index_a_id)},
                )
                try:
                    retrieval_a = await self._retrieve_for_index(
                        document_id=request.document_id,
                        index_id=request.index_a_id,
                        query=request.query,
                        side_config=cfg_a,
                        session_id=session_id,
                    )
                    ret_span.update(
                        output=_retrieval_trace_output(retrieval_a),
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

                async def _run_retrieval_span(
                    span_name: str,
                    *,
                    index_id: UUID,
                    side_cfg: SidePipelineConfig,
                ) -> RetrieveResponse:
                    span: SpanHandle = trace.start_span(
                        span_name,
                        input_data={
                            "query": request.query,
                            "top_k": side_cfg.top_k,
                            "retrieval_mode": side_cfg.retrieval_mode,
                            "use_reranker": side_cfg.use_reranker,
                        },
                        metadata={"index_id": str(index_id)},
                    )
                    try:
                        res = await self._retrieve_for_index(
                            document_id=request.document_id,
                            index_id=index_id,
                            query=request.query,
                            side_config=side_cfg,
                            session_id=session_id,
                        )
                        span.update(
                            output=_retrieval_trace_output(res),
                            metadata=res.telemetry.model_dump(mode="json"),
                        )
                        return res
                    finally:
                        span.end()

                async with asyncio.TaskGroup() as ret_tg:
                    ret_task_a = ret_tg.create_task(
                        _run_retrieval_span(
                            "retrieval_a",
                            index_id=request.index_a_id,
                            side_cfg=cfg_a,
                        )
                    )
                    ret_task_b = ret_tg.create_task(
                        _run_retrieval_span(
                            "retrieval_b",
                            index_id=index_b_id,
                            side_cfg=cfg_b,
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
                            side_config=cfg_a,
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
                            side_config=cfg_b,
                            chunks=chunks_b,
                            queue=queue,
                            trace=trace,
                        )
                    )

                response_a, metrics_a = task_a.result()
                response_b, metrics_b = task_b.result()

                eval_result: ArenaEvalResult | None = None
                if request.run_eval:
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
                        strict_citations_a=cfg_a.strict_citations,
                        strict_citations_b=cfg_b.strict_citations,
                        include_metadata_headers_a=cfg_a.include_metadata_headers,
                        include_metadata_headers_b=cfg_b.include_metadata_headers,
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
                    config_a=cfg_a.model_dump(mode="json"),
                    config_b=cfg_b.model_dump(mode="json"),
                    langfuse_trace_id=trace.trace_id,
                    created_at=created_at,
                )
                trace.update(
                    output={
                        "winner": eval_result.winner if eval_result is not None else None,
                        "total_ms_a": metrics_a.total_ms,
                        "total_ms_b": metrics_b.total_ms,
                        "response_a": response_a,
                        "response_b": response_b,
                        "metrics_a": metrics_a.model_dump(mode="json"),
                        "metrics_b": metrics_b.model_dump(mode="json"),
                        "eval_result": (
                            eval_result.model_dump(mode="json") if eval_result is not None else None
                        ),
                    }
                )
                done_payload: dict[str, object] = {"run_id": str(run_id)}
                if trace.trace_id is not None:
                    done_payload["langfuse_trace_id"] = trace.trace_id
                    done_payload[
                        "langfuse_trace_url"
                    ] = await self._observability.resolve_trace_url(trace.trace_id)
                await queue.put(("done", done_payload))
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
                if run.retrieval_b is not None
                else snapshot_a
            )
            snapshot = snapshot_b if request.side == "b" else snapshot_a
            model_id = request.model or (run.model_a if request.side == "a" else run.model_b)
            stored_cfg_a = (
                SidePipelineConfig.model_validate(run.config_a)
                if run.config_a
                else SidePipelineConfig()
            )
            stored_cfg_b = (
                SidePipelineConfig.model_validate(run.config_b)
                if run.config_b
                else SidePipelineConfig()
            )
            base_cfg = stored_cfg_b if request.side == "b" else stored_cfg_a
            side_cfg = base_cfg
            if request.config is not None:
                # Retry reuses stored chunks; only prompt/generation fields apply.
                side_cfg = side_cfg.model_copy(
                    update={
                        "temperature": request.config.temperature,
                        "max_tokens": request.config.max_tokens,
                        "strict_citations": request.config.strict_citations,
                        "include_metadata_headers": request.config.include_metadata_headers,
                    }
                )
            if request.temperature is not None:
                side_cfg = side_cfg.model_copy(update={"temperature": request.temperature})
            config_override: dict[str, object] | None = (
                side_cfg.model_dump(mode="json")
                if (request.config is not None or request.temperature is not None)
                else None
            )

            cfg_a = side_cfg if request.side == "a" else stored_cfg_a
            cfg_b = side_cfg if request.side == "b" else stored_cfg_b
            orig_metrics_a = SideMetrics.model_validate(run.metrics_a)
            orig_metrics_b = SideMetrics.model_validate(run.metrics_b)
            should_run_eval = (
                request.run_eval
                if request.run_eval is not None
                else (
                    run.eval_result is not None
                    or orig_metrics_a.error is not None
                    or orig_metrics_b.error is not None
                )
            )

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
                    side_config=side_cfg,
                    chunks=snapshot.chunks,
                    queue=queue,
                    trace=trace,
                )
                eval_result: ArenaEvalResult | None = None
                if should_run_eval and self._evaluator is not None:
                    refreshed = await self._update_run_side(
                        run_id=run_id,
                        session_id=session_id,
                        side=request.side,
                        model_id=model_id,
                        response_text=full_text,
                        metrics=metrics,
                        side_config=config_override,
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
                            strict_citations_a=cfg_a.strict_citations,
                            strict_citations_b=cfg_b.strict_citations,
                            include_metadata_headers_a=cfg_a.include_metadata_headers,
                            include_metadata_headers_b=cfg_b.include_metadata_headers,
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
                        side_config=config_override,
                        clear_eval_result=(request.run_eval is False),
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
        side_config: dict[str, object] | None = None,
        return_run: bool = False,
        clear_eval_result: bool = False,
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
                    if side_config is not None:
                        run.config_a = side_config
                else:
                    run.model_b = model_id
                    run.response_b = response_text
                    run.metrics_b = metrics.model_dump(mode="json")
                    if side_config is not None:
                        run.config_b = side_config
                if clear_eval_result:
                    run.eval_result = None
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
        config_a: dict[str, object] | None,
        config_b: dict[str, object] | None,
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
                        config_a=config_a,
                        config_b=config_b,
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
