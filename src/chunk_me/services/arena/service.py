"""Dual-mode parallel Arena service with multiplexed asyncio.TaskGroup SSE streaming."""

import asyncio
from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from chunk_me.core.budget import DailyBudgetTracker
from chunk_me.core.logging import get_logger
from chunk_me.core.sanitization import sanitize_fallback_reason
from chunk_me.db.models import ArenaRun
from chunk_me.observability import ObservabilityClient, TraceHandle
from chunk_me.schemas.arena import (
    ArenaMode,
    ArenaRetrySideRequest,
    ArenaSide,
    ArenaStreamRequest,
    SideMetrics,
    SidePipelineConfig,
)
from chunk_me.schemas.evals import ArenaEvalResult
from chunk_me.schemas.retrieval import RetrievedChunk, RetrieveResponse
from chunk_me.services.arena import repository, streaming, tracing
from chunk_me.services.arena.prompts import format_sse_event, order_chunks_for_context
from chunk_me.services.evaluator import ArenaEvaluator
from chunk_me.services.llm.base import StreamingLLMProvider
from chunk_me.services.retrieval import HybridRetrievalService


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

    async def load_accessible_run(
        self,
        session: AsyncSession,
        *,
        run_id: UUID,
        session_id: str,
    ) -> ArenaRun:
        """Load an ``ArenaRun`` owned by ``session_id`` on an accessible document."""
        return await repository.load_accessible_run(
            session,
            run_id=run_id,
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
        trace: TraceHandle | None = None,
        rerank_span_name: str = "rerank_llm",
    ) -> RetrieveResponse:
        async with self._session_factory() as session:
            result = await self._retrieval_service.retrieve(
                session,
                document_id=document_id,
                index_id=index_id,
                query=query,
                top_k=side_config.top_k,
                use_reranker=side_config.use_reranker,
                reranker_model=side_config.reranker_model,
                llm_reranker_model=side_config.llm_reranker_model,
                rrf_k=side_config.rrf_k,
                retrieval_mode=side_config.retrieval_mode,
                dense_weight=side_config.dense_weight,
                sparse_weight=side_config.sparse_weight,
                hydrate_parents=side_config.hydrate_parents,
                rerank_target=side_config.rerank_target,
                parent_score_aggregation=side_config.parent_score_aggregation,
                fts_mode=side_config.fts_mode,
                fts_length_norm=side_config.fts_length_norm,
                candidate_multiplier=side_config.candidate_multiplier,
                min_candidates=side_config.min_candidates,
                rerank_pool_size=side_config.rerank_pool_size,
                max_context_tokens=side_config.max_context_tokens,
                session_id=session_id,
                trace=trace,
                rerank_span_name=rerank_span_name,
            )
        ordered_chunks = order_chunks_for_context(result.chunks, side_config.context_order)
        if ordered_chunks != result.chunks:
            return result.model_copy(update={"chunks": ordered_chunks})
        return result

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
        return await streaming.stream_generation_side(
            side=side,
            model_id=model_id,
            query=query,
            side_config=side_config,
            chunks=chunks,
            queue=queue,
            providers=self._providers,
            semaphore=self._semaphore,
            budget_tracker=self._budget_tracker,
            trace=trace,
        )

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
        expect_abstention: bool = False,
    ) -> ArenaEvalResult | None:
        return await streaming.evaluate_and_score_run(
            evaluator=self._evaluator,
            budget_tracker=self._budget_tracker,
            trace=trace,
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
            judge_model=judge_model,
            expect_abstention=expect_abstention,
        )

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
        model_a = request.model_a
        model_b = request.model_b or request.model_a
        document_filename, index_meta_a, index_meta_b = await repository.load_trace_context(
            self._session_factory,
            document_id=request.document_id,
            index_a_id=request.index_a_id,
            index_b_id=index_b_id if request.mode != "model_comparison" else None,
            session_id=session_id,
            logger=self._logger,
        )
        effective_a = tracing.resolve_effective_retrieval_params(cfg_a, self._retrieval_service)
        effective_b = tracing.resolve_effective_retrieval_params(cfg_b, self._retrieval_service)
        active_judge = (
            request.judge_model
            or (self._evaluator.judge_model if self._evaluator is not None else None)
            if request.run_eval
            else None
        )
        spec = tracing.build_run_trace_spec(
            run_id=run_id,
            request=request,
            model_a=model_a,
            model_b=model_b,
            cfg_a=cfg_a,
            cfg_b=cfg_b,
            index_b_id=index_b_id,
            shared_retrieval=shared_retrieval,
            document_filename=document_filename,
            index_meta_a=index_meta_a,
            index_meta_b=index_meta_b,
            effective_a=effective_a,
            effective_b=effective_b,
            active_judge=active_judge,
        )
        trace = self._observability.start_trace(
            name=spec.name,
            session_id=session_id,
            tags=spec.tags,
            metadata=spec.metadata,
            input_data=spec.input_data,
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
                retrieval_a = await streaming.execute_retrieval_span(
                    trace,
                    "retrieval_shared",
                    query=request.query,
                    index_id=request.index_a_id,
                    side_cfg=cfg_a,
                    effective_ret=effective_a,
                    index_meta=index_meta_a,
                    retrieve_fn=lambda: self._retrieve_for_index(
                        document_id=request.document_id,
                        index_id=request.index_a_id,
                        query=request.query,
                        side_config=cfg_a,
                        session_id=session_id,
                        trace=trace,
                        rerank_span_name="rerank_llm",
                    ),
                )
                retrieval_b: RetrieveResponse | None = None
                snapshot_a = tracing.snapshot_payload(retrieval_a)
                snapshot_b: dict[str, object] | None = None
                yield format_sse_event("retrieval", {"side": "shared", **snapshot_a})
                chunks_a = retrieval_a.chunks
                chunks_b = retrieval_a.chunks
            else:
                async with asyncio.TaskGroup() as ret_tg:
                    ret_task_a = ret_tg.create_task(
                        streaming.execute_retrieval_span(
                            trace,
                            "retrieval_a",
                            query=request.query,
                            index_id=request.index_a_id,
                            side_cfg=cfg_a,
                            effective_ret=effective_a,
                            index_meta=index_meta_a,
                            retrieve_fn=lambda: self._retrieve_for_index(
                                document_id=request.document_id,
                                index_id=request.index_a_id,
                                query=request.query,
                                side_config=cfg_a,
                                session_id=session_id,
                                trace=trace,
                                rerank_span_name="rerank_llm_a",
                            ),
                        )
                    )
                    ret_task_b = ret_tg.create_task(
                        streaming.execute_retrieval_span(
                            trace,
                            "retrieval_b",
                            query=request.query,
                            index_id=index_b_id,
                            side_cfg=cfg_b,
                            effective_ret=effective_b,
                            index_meta=index_meta_b or index_meta_a,
                            retrieve_fn=lambda: self._retrieve_for_index(
                                document_id=request.document_id,
                                index_id=index_b_id,
                                query=request.query,
                                side_config=cfg_b,
                                session_id=session_id,
                                trace=trace,
                                rerank_span_name="rerank_llm_b",
                            ),
                        )
                    )
                retrieval_a = ret_task_a.result()
                retrieval_b = ret_task_b.result()
                snapshot_a = tracing.snapshot_payload(retrieval_a)
                snapshot_b = tracing.snapshot_payload(retrieval_b)
                yield format_sse_event("retrieval", {"side": "a", **snapshot_a})
                yield format_sse_event("retrieval", {"side": "b", **snapshot_b})
                chunks_a = retrieval_a.chunks
                chunks_b = retrieval_b.chunks
        except Exception as exc:
            if isinstance(exc, BaseExceptionGroup) and exc.exceptions:
                safe_err = "; ".join(
                    sanitize_fallback_reason(str(e) or type(e).__name__, max_len=200)
                    for e in exc.exceptions
                )[:400]
            else:
                safe_err = sanitize_fallback_reason(str(exc) or type(exc).__name__, max_len=400)
            trace.update(level="ERROR", status_message=safe_err)
            trace.end()
            yield format_sse_event("error", {"side": "global", "message": safe_err})
            yield format_sse_event("done", {"run_id": str(run_id)})
            return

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
                        expect_abstention=request.expect_abstention,
                    )
                    if eval_result is not None:
                        await queue.put(("eval_result", eval_result.model_dump(mode="json")))

                await repository.persist_run(
                    self._session_factory,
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
                    logger=self._logger,
                )
                trace.update(
                    output=tracing.build_run_trace_output(
                        response_a=response_a,
                        response_b=response_b,
                        metrics_a=metrics_a,
                        metrics_b=metrics_b,
                        retrieval_a=retrieval_a,
                        retrieval_b=retrieval_b,
                        eval_result=eval_result,
                    )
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
        async for frame in streaming.drain_sse_queue(queue, coordinator_task):
            yield frame

    async def stream_retry_side(
        self,
        *,
        run_id: UUID,
        request: ArenaRetrySideRequest,
        session_id: str,
    ) -> AsyncIterator[str]:
        """Re-run LLM generation for one side of an existing ``ArenaRun`` using stored chunks."""
        ctx = await repository.prepare_retry_context(
            self._session_factory,
            run_id=run_id,
            request=request,
            session_id=session_id,
        )
        document_filename, index_meta_a, index_meta_b = await repository.load_trace_context(
            self._session_factory,
            document_id=ctx.document_id,
            index_a_id=ctx.index_a_id,
            index_b_id=ctx.index_b_id,
            session_id=session_id,
            logger=self._logger,
        )
        effective_a = tracing.resolve_effective_retrieval_params(ctx.cfg_a, self._retrieval_service)
        effective_b = tracing.resolve_effective_retrieval_params(ctx.cfg_b, self._retrieval_service)
        active_judge = (
            request.judge_model
            or (self._evaluator.judge_model if self._evaluator is not None else None)
            if ctx.should_run_eval
            else None
        )
        spec = tracing.build_retry_trace_spec(
            run_id=run_id,
            document_id=ctx.document_id,
            index_a_id=ctx.index_a_id,
            index_b_id=ctx.index_b_id,
            query=ctx.query,
            mode=ctx.mode,
            side=request.side,
            model_id=ctx.model_id,
            model_a=ctx.model_a,
            model_b=ctx.model_b,
            cfg_a=ctx.cfg_a,
            cfg_b=ctx.cfg_b,
            document_filename=document_filename,
            index_meta_a=index_meta_a,
            index_meta_b=index_meta_b,
            effective_a=effective_a,
            effective_b=effective_b,
            should_run_eval=ctx.should_run_eval,
            effective_expect_abstention=ctx.effective_expect_abstention,
            active_judge=active_judge,
        )
        trace = self._observability.start_trace(
            name=spec.name,
            session_id=session_id,
            tags=spec.tags,
            metadata=spec.metadata,
            input_data=spec.input_data,
        )
        queue: asyncio.Queue[tuple[str, dict[str, object]] | None] = asyncio.Queue(maxsize=128)

        async def _run_retry() -> None:
            try:
                full_text, metrics = await self._stream_side(
                    side=request.side,
                    model_id=ctx.model_id,
                    query=ctx.query,
                    side_config=ctx.side_cfg,
                    chunks=ctx.snapshot.chunks,
                    queue=queue,
                    trace=trace,
                )
                eval_result: ArenaEvalResult | None = None
                if ctx.should_run_eval and self._evaluator is not None:
                    refreshed = await repository.update_run_side(
                        self._session_factory,
                        run_id=run_id,
                        session_id=session_id,
                        side=request.side,
                        model_id=ctx.model_id,
                        response_text=full_text,
                        metrics=metrics,
                        side_config=ctx.config_override,
                        return_run=True,
                        logger=self._logger,
                    )
                    if refreshed is not None:
                        metrics_a_obj = SideMetrics.model_validate(refreshed.metrics_a)
                        metrics_b_obj = SideMetrics.model_validate(refreshed.metrics_b)
                        eval_result = await self._evaluate_and_score(
                            trace=trace,
                            query=ctx.query,
                            mode=ctx.mode,
                            chunks_a=ctx.snapshot_a.chunks,
                            chunks_b=ctx.snapshot_b.chunks,
                            response_a=refreshed.response_a,
                            response_b=refreshed.response_b,
                            error_a=metrics_a_obj.error,
                            error_b=metrics_b_obj.error,
                            strict_citations_a=ctx.cfg_a.strict_citations,
                            strict_citations_b=ctx.cfg_b.strict_citations,
                            include_metadata_headers_a=ctx.cfg_a.include_metadata_headers,
                            include_metadata_headers_b=ctx.cfg_b.include_metadata_headers,
                            judge_model=request.judge_model,
                            expect_abstention=ctx.effective_expect_abstention,
                        )
                        if eval_result is not None:
                            await repository.update_run_eval(
                                self._session_factory,
                                run_id=run_id,
                                session_id=session_id,
                                eval_result=eval_result,
                                logger=self._logger,
                            )
                            await queue.put(("eval_result", eval_result.model_dump(mode="json")))
                else:
                    await repository.update_run_side(
                        self._session_factory,
                        run_id=run_id,
                        session_id=session_id,
                        side=request.side,
                        model_id=ctx.model_id,
                        response_text=full_text,
                        metrics=metrics,
                        side_config=ctx.config_override,
                        clear_eval_result=(request.run_eval is False),
                        logger=self._logger,
                    )
                trace.update(
                    output=tracing.build_retry_trace_output(
                        side=request.side,
                        model_id=ctx.model_id,
                        full_text=full_text,
                        metrics=metrics,
                        eval_result=eval_result,
                    )
                )
                await queue.put(("done", {"run_id": str(run_id), "side": request.side}))
            finally:
                trace.end()
                await queue.put(None)

        task = asyncio.create_task(_run_retry())
        async for frame in streaming.drain_sse_queue(queue, task):
            yield frame
