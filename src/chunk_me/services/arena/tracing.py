"""Langfuse trace naming, metadata flattening, and span/output builders for Arena runs."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

from chunk_me.observability import SpanHandle, TraceHandle
from chunk_me.schemas.arena import (
    ArenaMode,
    ArenaSide,
    ArenaStreamRequest,
    RetrievalSnapshot,
    SideMetrics,
    SidePipelineConfig,
)
from chunk_me.schemas.evals import ArenaEvalResult
from chunk_me.schemas.retrieval import RetrievedChunk, RetrieveResponse
from chunk_me.services.evaluator import JudgeUsage

if TYPE_CHECKING:
    from chunk_me.services.retrieval import HybridRetrievalService


@dataclass(frozen=True, slots=True)
class TraceSpec:
    """Prepared Langfuse trace specification."""

    name: str
    tags: list[str]
    metadata: dict[str, object]
    input_data: dict[str, object]


def _strip_chunk_snapshot_bloat(chunks: Sequence[RetrievedChunk]) -> list[RetrievedChunk]:
    """Remove duplicated ``raw_table_markdown`` blobs from persisted/traced chunk metadata."""
    cleaned: list[RetrievedChunk] = []
    for chunk in chunks:
        if "raw_table_markdown" in chunk.metadata_json:
            meta = {k: v for k, v in chunk.metadata_json.items() if k != "raw_table_markdown"}
            cleaned.append(chunk.model_copy(update={"metadata_json": meta}))
        else:
            cleaned.append(chunk)
    return cleaned


def snapshot_payload(result: RetrieveResponse) -> dict[str, object]:
    """Serialize a ``RetrieveResponse`` into the persisted Arena retrieval snapshot."""
    return RetrievalSnapshot(
        chunks=_strip_chunk_snapshot_bloat(result.chunks),
        near_miss_chunks=_strip_chunk_snapshot_bloat(result.near_miss_chunks),
        telemetry=result.telemetry,
    ).model_dump(mode="json")


def retrieval_trace_output(result: RetrieveResponse) -> dict[str, object]:
    """Serialize retrieval chunks, near-misses, and telemetry for Langfuse span output."""
    chunks = _strip_chunk_snapshot_bloat(result.chunks)
    near_misses = _strip_chunk_snapshot_bloat(result.near_miss_chunks)
    return {
        "chunk_count": len(chunks),
        "near_miss_count": len(near_misses),
        "telemetry": result.telemetry.model_dump(mode="json"),
        "chunks": [c.model_dump(mode="json") for c in chunks],
        "near_miss_chunks": [c.model_dump(mode="json") for c in near_misses],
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
    if "use_custom_instructions" in diff_keys and "custom_instructions" in diff_keys:
        diff_keys.remove("custom_instructions")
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
        if key == "use_custom_instructions":
            return f"doc_rules({'on' if val_a else 'off'}_vs_{'on' if val_b else 'off'})"
        if key == "custom_instructions":
            return "prompt_a_vs_b"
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


def resolve_effective_retrieval_params(
    cfg: SidePipelineConfig,
    retrieval_service: "HybridRetrievalService",
) -> dict[str, object]:
    """Resolve effective retrieval defaults from ``retrieval_service`` for trace metadata."""
    from chunk_me.services.retrieval.service import DEFAULT_RETRIEVAL_DEFAULTS, RetrievalDefaults

    defaults_fn = getattr(retrieval_service, "retrieval_defaults", None)
    defaults: RetrievalDefaults = (
        defaults_fn() if callable(defaults_fn) else DEFAULT_RETRIEVAL_DEFAULTS
    )

    cand_mult = (
        cfg.candidate_multiplier
        if cfg.candidate_multiplier is not None
        else defaults.candidate_multiplier
    )
    min_cand = cfg.min_candidates if cfg.min_candidates is not None else defaults.min_candidates
    rerank_pool: int | None = None
    effective_reranker_model: str | None = None
    effective_llm_reranker_model: str | None = None
    if cfg.use_reranker:
        rerank_pool = (
            cfg.rerank_pool_size
            if cfg.rerank_pool_size is not None
            else max(cfg.top_k * defaults.rerank_pool_multiplier, defaults.min_rerank_pool)
        )
        effective_reranker_model = (
            cfg.reranker_model or defaults.default_reranker_model or "ms-marco-MiniLM-L-12-v2"
        )
        if effective_reranker_model == "llm_listwise":
            effective_llm_reranker_model = (
                cfg.llm_reranker_model or defaults.default_llm_reranker_model
            )
    return {
        "candidate_multiplier": cand_mult,
        "min_candidates": min_cand,
        "rerank_pool_size": rerank_pool,
        "reranker_model": effective_reranker_model,
        "llm_reranker_model": effective_llm_reranker_model,
    }


def flatten_index_metadata(
    prefix: str,
    index_meta: Mapping[str, object] | None,
) -> dict[str, object]:
    """Flatten index strategy/config fields into Langfuse metadata key-value pairs."""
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


def flatten_side_config_metadata(
    prefix: str,
    cfg: SidePipelineConfig,
    effective_retrieval: Mapping[str, object],
) -> dict[str, object]:
    """Flatten side pipeline settings and effective retrieval defaults for Langfuse metadata."""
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


def build_retrieval_span_input(
    *,
    query: str,
    index_id: UUID,
    side_cfg: SidePipelineConfig,
    effective_retrieval: Mapping[str, object],
    index_meta: Mapping[str, object] | None,
) -> dict[str, object]:
    """Construct the structured input payload attached to a retrieval Langfuse span."""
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


def build_run_trace_spec(
    *,
    run_id: UUID,
    request: ArenaStreamRequest,
    model_a: str,
    model_b: str,
    cfg_a: SidePipelineConfig,
    cfg_b: SidePipelineConfig,
    index_b_id: UUID,
    shared_retrieval: bool,
    document_filename: str | None,
    index_meta_a: Mapping[str, object] | None,
    index_meta_b: Mapping[str, object] | None,
    effective_a: Mapping[str, object],
    effective_b: Mapping[str, object],
    active_judge: str | None,
) -> TraceSpec:
    """Build trace name, tags, metadata, and input payload for a full Arena run."""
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
    if cfg_a.custom_instructions or cfg_b.custom_instructions:
        trace_tags.append("doc_rules")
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
    trace_metadata.update(flatten_index_metadata("a", index_meta_a))
    trace_metadata.update(flatten_index_metadata("b", index_meta_b or index_meta_a))
    trace_metadata.update(flatten_side_config_metadata("a", cfg_a, effective_a))
    trace_metadata.update(flatten_side_config_metadata("b", cfg_b, effective_b))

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
        "custom_instructions_a": cfg_a.custom_instructions,
        "custom_instructions_b": cfg_b.custom_instructions,
        "effective_retrieval_a": dict(effective_a),
        "effective_retrieval_b": dict(effective_b),
    }
    if request.batch_id:
        trace_input["batch_id"] = request.batch_id
        trace_input["batch_index"] = request.batch_index
        trace_input["batch_size"] = request.batch_size
    if request.expect_abstention:
        trace_input["expect_abstention"] = True

    return TraceSpec(
        name=trace_name,
        tags=trace_tags,
        metadata=trace_metadata,
        input_data=trace_input,
    )


def build_retry_trace_spec(
    *,
    run_id: UUID,
    document_id: UUID,
    index_a_id: UUID,
    index_b_id: UUID | None,
    query: str,
    mode: ArenaMode,
    side: ArenaSide,
    model_id: str,
    model_a: str,
    model_b: str,
    cfg_a: SidePipelineConfig,
    cfg_b: SidePipelineConfig,
    document_filename: str | None,
    index_meta_a: Mapping[str, object] | None,
    index_meta_b: Mapping[str, object] | None,
    effective_a: Mapping[str, object],
    effective_b: Mapping[str, object],
    should_run_eval: bool,
    effective_expect_abstention: bool,
    active_judge: str | None,
) -> TraceSpec:
    """Build trace name, tags, metadata, and input payload for a single-side retry."""
    retry_tags = ["arena", "retry", mode, side]
    if effective_expect_abstention:
        retry_tags.append("abstention_probe")
    if not should_run_eval:
        retry_tags.append("no_eval")
    if cfg_a.custom_instructions or cfg_b.custom_instructions:
        retry_tags.append("doc_rules")

    retry_metadata: dict[str, object] = {
        "run_id": str(run_id),
        "document_id": str(document_id),
        "mode": mode,
        "side": side,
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
    retry_metadata.update(flatten_index_metadata("a", index_meta_a))
    retry_metadata.update(flatten_index_metadata("b", index_meta_b or index_meta_a))
    retry_metadata.update(flatten_side_config_metadata("a", cfg_a, effective_a))
    retry_metadata.update(flatten_side_config_metadata("b", cfg_b, effective_b))

    retry_input: dict[str, object] = {
        "run_id": str(run_id),
        "query": query,
        "document_id": str(document_id),
        "document_filename": document_filename,
        "mode": mode,
        "side": side,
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
        "custom_instructions_a": cfg_a.custom_instructions,
        "custom_instructions_b": cfg_b.custom_instructions,
        "expect_abstention": effective_expect_abstention,
    }

    return TraceSpec(
        name=_build_retry_trace_name(side=side, model_id=model_id, mode=mode),
        tags=retry_tags,
        metadata=retry_metadata,
        input_data=retry_input,
    )


def build_run_trace_output(
    *,
    response_a: str,
    response_b: str,
    metrics_a: SideMetrics,
    metrics_b: SideMetrics,
    retrieval_a: RetrieveResponse,
    retrieval_b: RetrieveResponse | None,
    eval_result: ArenaEvalResult | None,
) -> dict[str, object]:
    """Assemble trace output payload for a completed Arena comparison run."""
    return {
        "winner": eval_result.winner if eval_result is not None else None,
        "total_ms_a": metrics_a.total_ms,
        "total_ms_b": metrics_b.total_ms,
        "rerank_cost_usd_a": retrieval_a.telemetry.rerank_cost_usd,
        "rerank_cost_usd_b": (
            retrieval_b.telemetry.rerank_cost_usd if retrieval_b is not None else 0.0
        ),
        "response_a": response_a,
        "response_b": response_b,
        "metrics_a": metrics_a.model_dump(mode="json"),
        "metrics_b": metrics_b.model_dump(mode="json"),
        "eval_result": eval_result.model_dump(mode="json") if eval_result is not None else None,
    }


def build_retry_trace_output(
    *,
    side: ArenaSide,
    model_id: str,
    full_text: str,
    metrics: SideMetrics,
    eval_result: ArenaEvalResult | None,
) -> dict[str, object]:
    """Assemble trace output payload for a completed single-side Arena retry."""
    return {
        "side": side,
        "model": model_id,
        "response": full_text,
        "metrics": metrics.model_dump(mode="json"),
        "winner": eval_result.winner if eval_result is not None else None,
        "eval_result": eval_result.model_dump(mode="json") if eval_result is not None else None,
    }


def record_eval_span_and_scores(
    *,
    trace: TraceHandle,
    judge_span: SpanHandle,
    eval_result: ArenaEvalResult,
    judge_usage: JudgeUsage,
) -> None:
    """Update and close the judge generation span and attach categorical/numeric scores."""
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
