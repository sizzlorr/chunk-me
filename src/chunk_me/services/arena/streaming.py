"""Per-side streaming generation and live judge scoring helpers for Arena runs."""

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime
from uuid import UUID

from chunk_me.core.budget import BudgetReservation, DailyBudgetTracker
from chunk_me.core.sanitization import sanitize_fallback_reason
from chunk_me.observability import SpanHandle, TraceHandle
from chunk_me.schemas.arena import ArenaMode, ArenaSide, SideMetrics, SidePipelineConfig
from chunk_me.schemas.evals import ArenaEvalResult
from chunk_me.schemas.retrieval import RetrievedChunk, RetrieveResponse
from chunk_me.services.arena import tracing
from chunk_me.services.arena.prompts import build_grounded_rag_prompt, format_sse_event
from chunk_me.services.chunkers.base import count_tokens
from chunk_me.services.evaluator import ArenaEvaluator
from chunk_me.services.llm.base import StreamingLLMProvider
from chunk_me.services.llm.catalog import calculate_cost_usd, get_model_spec


def make_end_trace_once(trace: TraceHandle) -> Callable[[], None]:
    """Return an idempotent callback ensuring ``trace.end()`` runs at most once."""
    ended = False

    def _end_once() -> None:
        nonlocal ended
        if not ended:
            ended = True
            trace.end()

    return _end_once


async def drain_sse_queue(
    queue: asyncio.Queue[tuple[str, dict[str, object]] | None],
    task: asyncio.Task[None],
) -> AsyncIterator[str]:
    """Yield formatted SSE events from ``queue`` until sentinel, cancelling ``task`` on exit."""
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


async def execute_retrieval_span(
    trace: TraceHandle,
    span_name: str,
    *,
    query: str,
    index_id: UUID,
    side_cfg: SidePipelineConfig,
    effective_ret: Mapping[str, object],
    index_meta: Mapping[str, object] | None,
    retrieve_fn: Callable[[], Awaitable[RetrieveResponse]],
) -> RetrieveResponse:
    """Wrap a retrieval coroutine call inside a Langfuse span with full config metadata."""
    span_base_meta: dict[str, object] = {
        "index_id": str(index_id),
        **tracing.flatten_index_metadata("", index_meta),
    }
    span: SpanHandle = trace.start_span(
        span_name,
        input_data=tracing.build_retrieval_span_input(
            query=query,
            index_id=index_id,
            side_cfg=side_cfg,
            effective_retrieval=effective_ret,
            index_meta=index_meta,
        ),
        metadata=span_base_meta,
    )
    try:
        res = await retrieve_fn()
        span.update(
            output=tracing.retrieval_trace_output(res),
            metadata={**span_base_meta, **res.telemetry.model_dump(mode="json")},
        )
        return res
    finally:
        span.end()


async def stream_generation_side(
    *,
    side: ArenaSide,
    model_id: str,
    query: str,
    side_config: SidePipelineConfig,
    chunks: Sequence[RetrievedChunk],
    queue: asyncio.Queue[tuple[str, dict[str, object]] | None],
    providers: Mapping[str, StreamingLLMProvider],
    semaphore: asyncio.Semaphore,
    budget_tracker: DailyBudgetTracker | None = None,
    trace: TraceHandle | None = None,
) -> tuple[str, SideMetrics]:
    """Stream one Arena side's grounded generation, isolating errors and tracking spend."""
    system_prompt, user_prompt = build_grounded_rag_prompt(
        query,
        chunks,
        strict_citations=side_config.strict_citations,
        include_metadata_headers=side_config.include_metadata_headers,
        custom_instructions=side_config.custom_instructions,
    )
    started = time.perf_counter()
    ttft_ms: float | None = None
    completion_start_time: datetime | None = None
    parts: list[str] = []
    input_tokens = 0
    output_tokens = 0
    finish_reason: str | None = None
    error_message: str | None = None
    gen_base_meta: dict[str, object] = {
        "side": side,
        "temperature": side_config.temperature,
        "max_tokens": side_config.max_tokens,
        "strict_citations": side_config.strict_citations,
        "context_order": side_config.context_order,
        "include_metadata_headers": side_config.include_metadata_headers,
        "use_custom_instructions": side_config.use_custom_instructions,
        "has_custom_instructions": bool(side_config.custom_instructions),
    }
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
                "use_custom_instructions": side_config.use_custom_instructions,
                "custom_instructions": side_config.custom_instructions,
                "temperature": side_config.temperature,
                "max_tokens": side_config.max_tokens,
            },
            metadata=gen_base_meta,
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
        provider = providers.get(spec.provider)
        if provider is None:
            raise RuntimeError(f"Provider '{spec.provider}' is not configured.")

        if budget_tracker is not None:
            est_input = count_tokens(system_prompt) + count_tokens(user_prompt)
            est_output = min(side_config.max_tokens, 1024)
            est_cost = calculate_cost_usd(
                model_id,
                input_tokens=est_input,
                output_tokens=est_output,
            )
            reservation = await budget_tracker.reserve(est_cost)
            if not reservation.allowed:
                error_message = "Daily global AI budget cap reached. Budget resets at 00:00 UTC."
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
                            **gen_base_meta,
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

        async with semaphore:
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
        error_message = sanitize_fallback_reason(str(exc) or type(exc).__name__, max_len=400)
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
        if budget_tracker is not None and reservation is not None and reservation.allowed:
            with contextlib.suppress(Exception):
                await budget_tracker.reconcile(reservation, actual_usd=cost_usd)

    if error_message is None and not full_text.strip():
        if finish_reason and finish_reason.lower() in {"length", "max_tokens"}:
            error_message = (
                f"Model reached max_tokens ({side_config.max_tokens}) before producing "
                "visible text (likely consumed by hidden reasoning tokens). "
                "Click Retry or increase max_tokens."
            )
        else:
            error_message = "Model completed without returning any visible text."
        await queue.put(("error", {"side": side, "message": error_message}))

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
                **gen_base_meta,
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


async def evaluate_and_score_run(
    *,
    evaluator: ArenaEvaluator | None,
    budget_tracker: DailyBudgetTracker | None,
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
    custom_instructions_a: str | None = None,
    custom_instructions_b: str | None = None,
    judge_model: str | None = None,
    expect_abstention: bool = False,
) -> ArenaEvalResult | None:
    """Run live LLM-as-a-Judge grading, record judge spend, and attach trace scores."""
    if evaluator is None:
        return None

    active_judge = judge_model or evaluator.judge_model
    include_citations = strict_citations_a and strict_citations_b
    rubric = (
        "abstention" if expect_abstention else ("standard" if include_citations else "no_citations")
    )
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
            "include_metadata_headers_a": include_metadata_headers_a,
            "include_metadata_headers_b": include_metadata_headers_b,
            "custom_instructions_a": custom_instructions_a,
            "custom_instructions_b": custom_instructions_b,
            "expect_abstention": expect_abstention,
            "rubric": rubric,
        },
        metadata={
            "judge_model": active_judge,
            "expect_abstention": expect_abstention,
            "has_custom_instructions": bool(custom_instructions_a or custom_instructions_b),
        },
    )
    eval_result, judge_usage = await evaluator.evaluate_run_with_usage(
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
        custom_instructions_a=custom_instructions_a,
        custom_instructions_b=custom_instructions_b,
        judge_model=active_judge,
        expect_abstention=expect_abstention,
    )
    if budget_tracker is not None and judge_usage.cost_usd > 0.0:
        with contextlib.suppress(Exception):
            await budget_tracker.record_spend(judge_usage.cost_usd)
    tracing.record_eval_span_and_scores(
        trace=trace,
        judge_span=judge_span,
        eval_result=eval_result,
        judge_usage=judge_usage,
    )
    return eval_result


def format_retrieval_exception(exc: Exception) -> str:
    """Format a retrieval or ``BaseExceptionGroup`` failure into a safe SSE error message."""
    if isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        return "; ".join(
            sanitize_fallback_reason(str(e) or type(e).__name__, max_len=200)
            for e in exc.exceptions
        )[:400]
    return sanitize_fallback_reason(str(exc) or type(exc).__name__, max_len=400)


async def run_parallel_retrieval_spans(
    *,
    trace: TraceHandle,
    query: str,
    index_a_id: UUID,
    index_b_id: UUID,
    cfg_a: SidePipelineConfig,
    cfg_b: SidePipelineConfig,
    effective_a: Mapping[str, object],
    effective_b: Mapping[str, object],
    index_meta_a: Mapping[str, object] | None,
    index_meta_b: Mapping[str, object] | None,
    retrieve_a: Callable[[], Awaitable[RetrieveResponse]],
    retrieve_b: Callable[[], Awaitable[RetrieveResponse]],
) -> tuple[RetrieveResponse, RetrieveResponse]:
    """Execute independent Side A and Side B retrieval spans concurrently via TaskGroup."""
    async with asyncio.TaskGroup() as ret_tg:
        task_a = ret_tg.create_task(
            execute_retrieval_span(
                trace,
                "retrieval_a",
                query=query,
                index_id=index_a_id,
                side_cfg=cfg_a,
                effective_ret=effective_a,
                index_meta=index_meta_a,
                retrieve_fn=retrieve_a,
            )
        )
        task_b = ret_tg.create_task(
            execute_retrieval_span(
                trace,
                "retrieval_b",
                query=query,
                index_id=index_b_id,
                side_cfg=cfg_b,
                effective_ret=effective_b,
                index_meta=index_meta_b or index_meta_a,
                retrieve_fn=retrieve_b,
            )
        )
    return task_a.result(), task_b.result()
