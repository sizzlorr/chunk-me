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
from chunk_me.core.prompt_safety import UNTRUSTED_CONTEXT_RULE, wrap_untrusted_context
from chunk_me.db.models import ArenaRun, Document, DocumentIndex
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
from chunk_me.services.evaluator import ArenaEvaluator, sanitize_fallback_reason
from chunk_me.services.llm.base import StreamingLLMProvider
from chunk_me.services.llm.catalog import calculate_cost_usd, get_model_spec
from chunk_me.services.retrieval import HybridRetrievalService

_RAG_SYSTEM_PROMPT = (
    "You are a precise technical RAG assistant inside the ChunkMe Arena workbench. "
    "Answer the user's question strictly using the numbered context passages below. "
    "Every factual claim MUST include inline numeric citations like [1] or [2] matching "
    "the passage numbers. Never invent citation numbers outside the provided range. "
    "If the context does not contain enough information to answer, state clearly what is missing.\n"
    f"{UNTRUSTED_CONTEXT_RULE}"
)

_RAG_STANDARD_SYSTEM_PROMPT = (
    "You are a precise technical RAG assistant inside the ChunkMe Arena workbench. "
    "Answer the user's question strictly using the context passages below. "
    "Be clear, concise, and faithful to the provided text. "
    "If the context does not contain enough information to answer, state clearly what is missing.\n"
    f"{UNTRUSTED_CONTEXT_RULE}"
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

    wrapped_context = wrap_untrusted_context(context_block)
    user_prompt = f"Context Passages:\n{wrapped_context}\n\nQuestion:\n{query}"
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


def _short_model_name(model_id: str) -> str:
    return model_id.split("/", 1)[-1]


def _short_index_label(index_meta: Mapping[str, object] | None) -> str:
    if not index_meta:
        return "index"
    strategy = str(index_meta.get("strategy") or "index")
    raw_cfg = index_meta.get("config")
    cfg = raw_cfg if isinstance(raw_cfg, Mapping) else {}

    if strategy == "recursive":
        base = f"recursive({cfg.get('chunk_size', '?')}/{cfg.get('chunk_overlap', '?')})"
    elif strategy == "parent_child":
        base = (
            f"parent_child({cfg.get('parent_chunk_size', '?')}/{cfg.get('child_chunk_size', '?')})"
        )
    elif strategy == "semantic":
        max_sz = cfg.get("max_chunk_size")
        max_part = f",max={max_sz}" if max_sz is not None else ""
        base = f"semantic(t={cfg.get('breakpoint_threshold', '?')}{max_part})"
    elif strategy == "markdown":
        base = f"markdown(max={cfg.get('max_chunk_size', '?')})"
    else:
        base = strategy

    tags: list[str] = []
    if cfg.get("contextual_prefix"):
        tags.append("+pfx")
    if cfg.get("embedding_provider") == "openrouter":
        tags.append("+or")
    return f"{base}{''.join(tags)}"


def _ablation_diff_label(cfg_a: SidePipelineConfig, cfg_b: SidePipelineConfig) -> str:
    dump_a = cfg_a.model_dump(mode="json")
    dump_b = cfg_b.model_dump(mode="json")
    diff_keys = [key for key in dump_a if dump_a[key] != dump_b.get(key)]
    if not diff_keys:
        return "same"
    if len(diff_keys) == 1:
        key = diff_keys[0]
        val_a = dump_a[key]
        val_b = dump_b[key]
        if key == "use_reranker":
            return f"rerank({'on' if val_a else 'off'}_vs_{'on' if val_b else 'off'})"
        if key == "reranker_model":
            return f"reranker({val_a or 'default'}_vs_{val_b or 'default'})"
        if key == "llm_reranker_model":
            lbl_a = _short_model_name(str(val_a)) if val_a else "default"
            lbl_b = _short_model_name(str(val_b)) if val_b else "default"
            return f"reranker_llm({lbl_a}_vs_{lbl_b})"
        if key == "retrieval_mode":
            return f"retrieval({val_a}_vs_{val_b})"
        if key == "hydrate_parents":
            return f"hydration({'on' if val_a else 'off'}_vs_{'on' if val_b else 'off'})"
        if key == "strict_citations":
            return f"citations({'strict' if val_a else 'free'}_vs_{'strict' if val_b else 'free'})"
        if key == "parent_score_aggregation":
            return f"parent_agg({val_a}_vs_{val_b})"
        return f"{key}({val_a}_vs_{val_b})"
    if len(diff_keys) <= 3:
        return "+".join(diff_keys)
    return "custom"


def _build_arena_trace_name(
    *,
    mode: ArenaMode,
    model_a: str,
    model_b: str,
    cfg_a: SidePipelineConfig,
    cfg_b: SidePipelineConfig,
    index_meta_a: Mapping[str, object] | None,
    index_meta_b: Mapping[str, object] | None,
    batch_id: str | None = None,
) -> str:
    prefix = "batch/" if batch_id else ""
    if mode == "model_comparison":
        raw_name = (
            f"{prefix}model_cmp: {_short_model_name(model_a)} vs {_short_model_name(model_b)}"
        )
    elif mode == "strategy_comparison":
        label_a = _short_index_label(index_meta_a)
        label_b = _short_index_label(index_meta_b)
        raw_name = f"{prefix}strategy_cmp: {label_a} vs {label_b}"
    else:
        diff_label = _ablation_diff_label(cfg_a, cfg_b)
        raw_name = f"{prefix}ablation: {diff_label} | {_short_index_label(index_meta_a)}"
    return raw_name[:120]


def _build_retry_trace_name(*, side: ArenaSide, model_id: str, mode: ArenaMode) -> str:
    mode_short = (
        "model_cmp"
        if mode == "model_comparison"
        else ("strategy_cmp" if mode == "strategy_comparison" else "ablation")
    )
    return f"retry_{side}: {_short_model_name(model_id)} ({mode_short})"[:120]


def _resolve_effective_retrieval_params(
    cfg: SidePipelineConfig,
    retrieval_service: HybridRetrievalService,
) -> dict[str, object]:
    default_mult = getattr(retrieval_service, "_candidate_multiplier", 4)
    default_min_cand = getattr(retrieval_service, "_min_candidates", 30)
    default_pool_mult = getattr(retrieval_service, "_rerank_pool_multiplier", 3)
    default_min_pool = getattr(retrieval_service, "_min_rerank_pool", 20)

    cand_mult = cfg.candidate_multiplier if cfg.candidate_multiplier is not None else default_mult
    min_cand = cfg.min_candidates if cfg.min_candidates is not None else default_min_cand
    rerank_pool: int | None = None
    effective_reranker_model: str | None = None
    effective_llm_reranker_model: str | None = None
    if cfg.use_reranker:
        rerank_pool = (
            cfg.rerank_pool_size
            if cfg.rerank_pool_size is not None
            else max(cfg.top_k * int(default_pool_mult), int(default_min_pool))
        )
        resolver = getattr(retrieval_service, "resolve_default_reranker_model", None)
        default_reranker = resolver() if callable(resolver) else None
        effective_reranker_model = cfg.reranker_model or (
            default_reranker if isinstance(default_reranker, str) else "ms-marco-MiniLM-L-12-v2"
        )
        if effective_reranker_model == "llm_listwise":
            llm_resolver = getattr(retrieval_service, "resolve_default_llm_reranker_model", None)
            default_llm_reranker = llm_resolver() if callable(llm_resolver) else None
            effective_llm_reranker_model = cfg.llm_reranker_model or (
                default_llm_reranker if isinstance(default_llm_reranker, str) else None
            )
    return {
        "candidate_multiplier": cand_mult,
        "min_candidates": min_cand,
        "rerank_pool_size": rerank_pool,
        "reranker_model": effective_reranker_model,
        "llm_reranker_model": effective_llm_reranker_model,
    }


def _flatten_index_metadata(
    prefix: str,
    index_meta: Mapping[str, object] | None,
) -> dict[str, object]:
    if not index_meta:
        return {}
    suffix = f"_{prefix}" if prefix else ""
    flat: dict[str, object] = {}
    for src_key, dst_key in (
        ("strategy", "chunk_strategy"),
        ("config_hash", "chunk_config_hash"),
        ("total_chunks", "chunk_total"),
    ):
        val = index_meta.get(src_key)
        if val is not None:
            flat[f"{dst_key}{suffix}"] = val

    raw_cfg = index_meta.get("config")
    if isinstance(raw_cfg, Mapping):
        scalar_keys = (
            "contextual_prefix",
            "embedding_provider",
            "chunk_size",
            "chunk_overlap",
            "parent_chunk_size",
            "parent_overlap",
            "child_chunk_size",
            "child_overlap",
            "breakpoint_threshold",
            "min_chunk_size",
            "max_chunk_size",
            "probe_window_threshold",
            "probe_window_tokens",
            "strip_headers",
            "repeat_section_header",
        )
        for key in scalar_keys:
            val = raw_cfg.get(key)
            if val is not None:
                flat[f"{key}{suffix}"] = val
        headers = raw_cfg.get("headers_to_split_on")
        if isinstance(headers, list) and headers:
            flat[f"headers_to_split_on{suffix}"] = " ".join(str(h) for h in headers)
        separators = raw_cfg.get("separators")
        if isinstance(separators, list) and separators:
            flat[f"separators{suffix}"] = json.dumps(separators)
    return flat


def _flatten_side_config_metadata(
    prefix: str,
    cfg: SidePipelineConfig,
    effective_retrieval: Mapping[str, object],
) -> dict[str, object]:
    dumped = cfg.model_dump(mode="json")
    if not cfg.use_reranker:
        dumped.pop("reranker_model", None)
        dumped.pop("llm_reranker_model", None)
    elif effective_retrieval.get("reranker_model") != "llm_listwise":
        dumped.pop("llm_reranker_model", None)
    for key, val in effective_retrieval.items():
        if val is not None:
            dumped[key] = val
    return {f"{key}_{prefix}": val for key, val in dumped.items() if val is not None}


def _build_retrieval_span_input(
    *,
    query: str,
    index_id: UUID,
    side_cfg: SidePipelineConfig,
    effective_retrieval: Mapping[str, object],
    index_meta: Mapping[str, object] | None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "query": query,
        "index_id": str(index_id),
        "top_k": side_cfg.top_k,
        "retrieval_mode": side_cfg.retrieval_mode,
        "use_reranker": side_cfg.use_reranker,
        "reranker_model": side_cfg.reranker_model,
        "llm_reranker_model": side_cfg.llm_reranker_model,
        "max_context_tokens": side_cfg.max_context_tokens,
        "hydrate_parents": side_cfg.hydrate_parents,
        "rerank_target": side_cfg.rerank_target,
        "parent_score_aggregation": side_cfg.parent_score_aggregation,
        "rrf_k": side_cfg.rrf_k,
        "dense_weight": side_cfg.dense_weight,
        "sparse_weight": side_cfg.sparse_weight,
        "fts_mode": side_cfg.fts_mode,
        "fts_length_norm": side_cfg.fts_length_norm,
        "candidate_multiplier": side_cfg.candidate_multiplier,
        "min_candidates": side_cfg.min_candidates,
        "rerank_pool_size": side_cfg.rerank_pool_size,
        "context_order": side_cfg.context_order,
        "effective_retrieval": dict(effective_retrieval),
    }
    if index_meta is not None:
        payload["index_config"] = dict(index_meta)
    return payload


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

    async def _load_trace_context(
        self,
        *,
        document_id: UUID,
        index_a_id: UUID,
        index_b_id: UUID | None,
        session_id: str,
    ) -> tuple[str | None, dict[str, object] | None, dict[str, object] | None]:
        """Load document filename and index chunking configs for Langfuse trace enrichment."""
        try:
            async with self._session_factory() as session:
                if not hasattr(session, "scalar") or not hasattr(session, "scalars"):
                    return None, None, None

                doc_stmt = select(Document.filename).where(
                    Document.id == document_id,
                    Document.is_demo.is_(True) | (Document.session_id == session_id),
                )
                filename = await session.scalar(doc_stmt)

                target_ids = [index_a_id]
                if index_b_id is not None and index_b_id != index_a_id:
                    target_ids.append(index_b_id)

                idx_stmt = select(DocumentIndex).where(
                    DocumentIndex.document_id == document_id,
                    DocumentIndex.id.in_(target_ids),
                )
                index_rows = list(await session.scalars(idx_stmt))
                by_id: dict[UUID, dict[str, object]] = {
                    row.id: {
                        "index_id": str(row.id),
                        "strategy": row.strategy,
                        "config_hash": row.config_hash,
                        "total_chunks": row.total_chunks,
                        "config": dict(row.config),
                    }
                    for row in index_rows
                }
                meta_a = by_id.get(index_a_id)
                meta_b = by_id.get(index_b_id) if index_b_id is not None else None
                return filename, meta_a, meta_b
        except Exception as exc:
            self._logger.debug("arena_trace_context_load_failed", error=str(exc))
            return None, None, None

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
        gen_base_meta: dict[str, object] = {
            "side": side,
            "temperature": side_config.temperature,
            "max_tokens": side_config.max_tokens,
            "strict_citations": side_config.strict_citations,
            "context_order": side_config.context_order,
            "include_metadata_headers": side_config.include_metadata_headers,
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
            if self._budget_tracker is not None and reservation is not None and reservation.allowed:
                with contextlib.suppress(Exception):
                    await self._budget_tracker.reconcile(reservation, actual_usd=cost_usd)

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
        if self._evaluator is None:
            return None

        active_judge = judge_model or self._evaluator.judge_model
        include_citations = strict_citations_a and strict_citations_b
        rubric = (
            "abstention"
            if expect_abstention
            else ("standard" if include_citations else "no_citations")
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
                "expect_abstention": expect_abstention,
                "rubric": rubric,
            },
            metadata={
                "judge_model": active_judge,
                "expect_abstention": expect_abstention,
            },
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
            expect_abstention=expect_abstention,
        )
        if self._budget_tracker is not None and judge_usage.cost_usd > 0.0:
            with contextlib.suppress(Exception):
                await self._budget_tracker.record_spend(judge_usage.cost_usd)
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
                "judge_model": eval_result.judge_model,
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
        model_a = request.model_a
        model_b = request.model_b or request.model_a
        document_filename, index_meta_a, index_meta_b = await self._load_trace_context(
            document_id=request.document_id,
            index_a_id=request.index_a_id,
            index_b_id=index_b_id if request.mode != "model_comparison" else None,
            session_id=session_id,
        )
        effective_a = _resolve_effective_retrieval_params(cfg_a, self._retrieval_service)
        effective_b = _resolve_effective_retrieval_params(cfg_b, self._retrieval_service)
        active_judge = (
            request.judge_model
            or (self._evaluator.judge_model if self._evaluator is not None else None)
            if request.run_eval
            else None
        )
        trace_name = _build_arena_trace_name(
            mode=request.mode,
            model_a=model_a,
            model_b=model_b,
            cfg_a=cfg_a,
            cfg_b=cfg_b,
            index_meta_a=index_meta_a,
            index_meta_b=index_meta_b,
            batch_id=request.batch_id,
        )
        trace_tags = ["arena", request.mode]
        if request.batch_id:
            trace_tags.extend(["batch", f"batch:{request.batch_id}"])
        if request.expect_abstention:
            trace_tags.append("abstention_probe")
        if not request.run_eval:
            trace_tags.append("no_eval")

        trace_metadata: dict[str, object] = {
            "run_id": str(run_id),
            "document_id": str(request.document_id),
            "mode": request.mode,
            "model_a": model_a,
            "model_b": model_b,
            "index_a_id": str(request.index_a_id),
            "shared_retrieval": shared_retrieval,
            "run_eval": request.run_eval,
        }
        if request.expect_abstention:
            trace_metadata["expect_abstention"] = True
        if document_filename:
            trace_metadata["document_filename"] = document_filename
        if request.mode != "model_comparison":
            trace_metadata["index_b_id"] = str(index_b_id)
        if active_judge:
            trace_metadata["judge_model"] = active_judge
        if request.batch_id:
            trace_metadata["batch_id"] = request.batch_id
        if request.batch_index is not None:
            trace_metadata["batch_index"] = request.batch_index
        if request.batch_size is not None:
            trace_metadata["batch_size"] = request.batch_size
        trace_metadata.update(_flatten_index_metadata("a", index_meta_a))
        trace_metadata.update(_flatten_index_metadata("b", index_meta_b or index_meta_a))
        trace_metadata.update(_flatten_side_config_metadata("a", cfg_a, effective_a))
        trace_metadata.update(_flatten_side_config_metadata("b", cfg_b, effective_b))

        trace_input: dict[str, object] = {
            "query": request.query,
            "document_id": str(request.document_id),
            "document_filename": document_filename,
            "mode": request.mode,
            "run_eval": request.run_eval,
            "judge_model": active_judge,
            "shared_retrieval": shared_retrieval,
            "index_a_id": str(request.index_a_id),
            "index_b_id": str(index_b_id) if request.mode != "model_comparison" else None,
            "index_config_a": index_meta_a,
            "index_config_b": index_meta_b if request.mode != "model_comparison" else None,
            "model_a": model_a,
            "model_b": model_b,
            "config_a": cfg_a.model_dump(mode="json"),
            "config_b": cfg_b.model_dump(mode="json"),
            "effective_retrieval_a": effective_a,
            "effective_retrieval_b": effective_b,
        }
        if request.batch_id:
            trace_input["batch_id"] = request.batch_id
            trace_input["batch_index"] = request.batch_index
            trace_input["batch_size"] = request.batch_size
        if request.expect_abstention:
            trace_input["expect_abstention"] = True

        trace = self._observability.start_trace(
            name=trace_name,
            session_id=session_id,
            tags=trace_tags,
            metadata=trace_metadata,
            input_data=trace_input,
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
                base_ret_meta: dict[str, object] = {
                    "index_id": str(request.index_a_id),
                    **_flatten_index_metadata("", index_meta_a),
                }
                ret_span = trace.start_span(
                    "retrieval_shared",
                    input_data=_build_retrieval_span_input(
                        query=request.query,
                        index_id=request.index_a_id,
                        side_cfg=cfg_a,
                        effective_retrieval=effective_a,
                        index_meta=index_meta_a,
                    ),
                    metadata=base_ret_meta,
                )
                try:
                    retrieval_a = await self._retrieve_for_index(
                        document_id=request.document_id,
                        index_id=request.index_a_id,
                        query=request.query,
                        side_config=cfg_a,
                        session_id=session_id,
                        trace=trace,
                        rerank_span_name="rerank_llm",
                    )
                    ret_span.update(
                        output=_retrieval_trace_output(retrieval_a),
                        metadata={**base_ret_meta, **retrieval_a.telemetry.model_dump(mode="json")},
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
                    effective_ret: Mapping[str, object],
                    index_meta: Mapping[str, object] | None,
                    rerank_span_name: str,
                ) -> RetrieveResponse:
                    span_base_meta: dict[str, object] = {
                        "index_id": str(index_id),
                        **_flatten_index_metadata("", index_meta),
                    }
                    span: SpanHandle = trace.start_span(
                        span_name,
                        input_data=_build_retrieval_span_input(
                            query=request.query,
                            index_id=index_id,
                            side_cfg=side_cfg,
                            effective_retrieval=effective_ret,
                            index_meta=index_meta,
                        ),
                        metadata=span_base_meta,
                    )
                    try:
                        res = await self._retrieve_for_index(
                            document_id=request.document_id,
                            index_id=index_id,
                            query=request.query,
                            side_config=side_cfg,
                            session_id=session_id,
                            trace=trace,
                            rerank_span_name=rerank_span_name,
                        )
                        span.update(
                            output=_retrieval_trace_output(res),
                            metadata={**span_base_meta, **res.telemetry.model_dump(mode="json")},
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
                            effective_ret=effective_a,
                            index_meta=index_meta_a,
                            rerank_span_name="rerank_llm_a",
                        )
                    )
                    ret_task_b = ret_tg.create_task(
                        _run_retrieval_span(
                            "retrieval_b",
                            index_id=index_b_id,
                            side_cfg=cfg_b,
                            effective_ret=effective_b,
                            index_meta=index_meta_b or index_meta_a,
                            rerank_span_name="rerank_llm_b",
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
                        "rerank_cost_usd_a": retrieval_a.telemetry.rerank_cost_usd,
                        "rerank_cost_usd_b": (
                            retrieval_b.telemetry.rerank_cost_usd
                            if retrieval_b is not None
                            else 0.0
                        ),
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
            document_id = run.document_id
            index_a_id = run.index_a_id
            index_b_id = run.index_b_id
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
            model_a = model_id if request.side == "a" else run.model_a
            model_b = model_id if request.side == "b" else run.model_b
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
            effective_expect_abstention = (
                request.expect_abstention
                if request.expect_abstention is not None
                else (
                    isinstance(run.eval_result, dict)
                    and run.eval_result.get("rubric") == "abstention"
                )
            )

        document_filename, index_meta_a, index_meta_b = await self._load_trace_context(
            document_id=document_id,
            index_a_id=index_a_id,
            index_b_id=index_b_id,
            session_id=session_id,
        )
        effective_a = _resolve_effective_retrieval_params(cfg_a, self._retrieval_service)
        effective_b = _resolve_effective_retrieval_params(cfg_b, self._retrieval_service)
        active_judge = (
            request.judge_model
            or (self._evaluator.judge_model if self._evaluator is not None else None)
            if should_run_eval
            else None
        )
        retry_tags = ["arena", "retry", mode, request.side]
        if effective_expect_abstention:
            retry_tags.append("abstention_probe")
        if not should_run_eval:
            retry_tags.append("no_eval")

        retry_metadata: dict[str, object] = {
            "run_id": str(run_id),
            "document_id": str(document_id),
            "mode": mode,
            "side": request.side,
            "model": model_id,
            "model_a": model_a,
            "model_b": model_b,
            "index_a_id": str(index_a_id),
            "run_eval": should_run_eval,
        }
        if effective_expect_abstention:
            retry_metadata["expect_abstention"] = True
        if document_filename:
            retry_metadata["document_filename"] = document_filename
        if index_b_id is not None:
            retry_metadata["index_b_id"] = str(index_b_id)
        if active_judge:
            retry_metadata["judge_model"] = active_judge
        retry_metadata.update(_flatten_index_metadata("a", index_meta_a))
        retry_metadata.update(_flatten_index_metadata("b", index_meta_b or index_meta_a))
        retry_metadata.update(_flatten_side_config_metadata("a", cfg_a, effective_a))
        retry_metadata.update(_flatten_side_config_metadata("b", cfg_b, effective_b))

        retry_input: dict[str, object] = {
            "run_id": str(run_id),
            "query": query,
            "document_id": str(document_id),
            "document_filename": document_filename,
            "mode": mode,
            "side": request.side,
            "model": model_id,
            "model_a": model_a,
            "model_b": model_b,
            "run_eval": should_run_eval,
            "judge_model": active_judge,
            "index_a_id": str(index_a_id),
            "index_b_id": str(index_b_id) if index_b_id is not None else None,
            "index_config_a": index_meta_a,
            "index_config_b": index_meta_b,
            "config_a": cfg_a.model_dump(mode="json"),
            "config_b": cfg_b.model_dump(mode="json"),
            "expect_abstention": effective_expect_abstention,
        }

        trace = self._observability.start_trace(
            name=_build_retry_trace_name(side=request.side, model_id=model_id, mode=mode),
            session_id=session_id,
            tags=retry_tags,
            metadata=retry_metadata,
            input_data=retry_input,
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
                            expect_abstention=effective_expect_abstention,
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
                trace.update(
                    output={
                        "side": request.side,
                        "model": model_id,
                        "response": full_text,
                        "metrics": metrics.model_dump(mode="json"),
                        "winner": eval_result.winner if eval_result is not None else None,
                        "eval_result": (
                            eval_result.model_dump(mode="json") if eval_result is not None else None
                        ),
                    }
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
                        batch_id=request.batch_id,
                        batch_index=request.batch_index,
                        batch_size=request.batch_size,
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
