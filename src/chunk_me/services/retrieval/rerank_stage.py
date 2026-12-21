"""Cross-encoder and LLM listwise reranking stage helpers with graceful RRF fallback."""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

import structlog

from chunk_me.observability import TraceHandle
from chunk_me.schemas.retrieval import ParentScoreAggregation, RetrievedChunk
from chunk_me.services.reranker import (
    RerankCandidate,
    Reranker,
    RerankResult,
    RerankScore,
    TraceableReranker,
)
from chunk_me.services.retrieval.hydration import (
    FusedCandidate,
    HydratedCandidate,
    ParentChunkData,
    _aggregate_parent_score,
)


@dataclass(frozen=True, slots=True)
class RerankOutcome:
    """Internal reranking result with pool size and timeout observability."""

    chunks: list[RetrievedChunk]
    applied: bool
    candidates_scored: int
    timed_out: bool
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


def rrf_fallback(hydrated: Sequence[HydratedCandidate], top_k: int) -> list[RetrievedChunk]:
    """Convert pre-rerank hydrated candidates directly into ``RetrievedChunk`` results."""
    return [
        RetrievedChunk(
            chunk_id=item.chunk_id,
            source_chunk_id=item.source_chunk_id,
            parent_chunk_id=item.parent_chunk_id,
            chunk_level=item.chunk_level,
            chunk_index=item.chunk_index,
            content=item.content,
            matched_excerpt=item.matched_excerpt,
            token_count=item.token_count,
            page_number=item.page_number,
            section_path=item.section_path,
            dense_score=item.dense_score,
            sparse_score=item.sparse_score,
            rrf_score=item.rrf_score,
            rerank_score=None,
            raw_rank=item.raw_rank,
            final_rank=item.raw_rank,
            matched_child_count=item.matched_child_count,
            metadata_json=dict(item.metadata_json),
        )
        for item in hydrated[:top_k]
    ]


def get_reranker_metadata(
    target: Reranker | None,
) -> tuple[str | None, int | None, str | None]:
    """Extract ``(model_name, max_length, llm_model_id)`` metadata from a reranker instance."""
    if target is None:
        return None, None, None
    raw_model = getattr(target, "model_name", None)
    raw_max_len = getattr(target, "max_length", None)
    raw_llm_model = getattr(target, "llm_model_id", None)
    model_name = raw_model if isinstance(raw_model, str) else None
    max_length = (
        raw_max_len if isinstance(raw_max_len, int) and not isinstance(raw_max_len, bool) else None
    )
    llm_model_id = raw_llm_model if isinstance(raw_llm_model, str) else None
    return model_name, max_length, llm_model_id


def resolve_rerank_timeout(reranker: Reranker, default_timeout_seconds: float) -> float:
    """Resolve effective timeout preferring a reranker's own ``timeout_seconds`` attribute."""
    raw_timeout = getattr(reranker, "timeout_seconds", None)
    if isinstance(raw_timeout, int | float) and not isinstance(raw_timeout, bool):
        return max(0.01, float(raw_timeout))
    return default_timeout_seconds


async def invoke_reranker(
    reranker: Reranker,
    *,
    query: str,
    candidates: Sequence[RerankCandidate],
    top_k: int,
    trace: TraceHandle | None,
    span_name: str,
) -> RerankResult:
    """Run ``rerank_traced`` when supported, otherwise fall back to plain ``rerank``."""
    if isinstance(reranker, TraceableReranker):
        return await reranker.rerank_traced(
            query,
            candidates,
            top_k=top_k,
            trace=trace,
            span_name=span_name,
        )
    scores = await reranker.rerank(query, candidates, top_k=top_k)
    return RerankResult(scores=scores)


async def apply_child_rerank_then_hydrate(
    *,
    query: str,
    fused_candidates: Sequence[FusedCandidate],
    parents_by_id: Mapping[UUID, ParentChunkData],
    pre_rerank_hydrated: Sequence[HydratedCandidate],
    top_k: int,
    return_k: int | None = None,
    reranker: Reranker | None = None,
    pool_size: int,
    default_timeout_seconds: float,
    parent_score_aggregation: ParentScoreAggregation = "max",
    rrf_k: int = 60,
    trace: TraceHandle | None = None,
    rerank_span_name: str = "rerank_llm",
    logger: structlog.stdlib.BoundLogger,
) -> RerankOutcome:
    """Rerank child chunks before hydrating and aggregating sibling scores into parents."""
    limit = return_k if return_k is not None else top_k
    if not fused_candidates or reranker is None:
        return RerankOutcome(
            chunks=rrf_fallback(pre_rerank_hydrated, limit),
            applied=False,
            candidates_scored=0,
            timed_out=False,
        )

    child_pool = list(fused_candidates[:pool_size])
    eff_timeout = resolve_rerank_timeout(reranker, default_timeout_seconds)
    try:
        async with asyncio.timeout(eff_timeout):
            rerank_result = await invoke_reranker(
                reranker,
                query=query,
                candidates=[
                    RerankCandidate(id=str(item.chunk_id), text=item.content) for item in child_pool
                ],
                top_k=len(child_pool),
                trace=trace,
                span_name=rerank_span_name,
            )
    except TimeoutError:
        logger.warning(
            "reranker_timeout_fallback",
            reranker_model=getattr(reranker, "model_name", None),
            timeout_seconds=eff_timeout,
            pool_size=len(child_pool),
        )
        return RerankOutcome(
            chunks=rrf_fallback(pre_rerank_hydrated, limit),
            applied=False,
            candidates_scored=len(child_pool),
            timed_out=True,
        )
    except Exception as exc:
        logger.warning(
            "reranker_error_fallback",
            reranker_model=getattr(reranker, "model_name", None),
            pool_size=len(child_pool),
            error=str(exc),
        )
        return RerankOutcome(
            chunks=rrf_fallback(pre_rerank_hydrated, limit),
            applied=False,
            candidates_scored=len(child_pool),
            timed_out=False,
        )

    pre_rerank_by_id = {item.chunk_id: item for item in pre_rerank_hydrated}
    by_child_id = {str(item.chunk_id): item for item in child_pool}
    parent_groups: dict[UUID, list[tuple[int, RerankScore, FusedCandidate]]] = {}
    parent_first_pos: dict[UUID, int] = {}
    non_parent_entries: list[tuple[int, RerankScore, FusedCandidate]] = []
    seen_chunks: set[UUID] = set()

    for child_rank, scored in enumerate(rerank_result.scores, start=1):
        candidate = by_child_id.get(scored.id)
        if candidate is None:
            continue

        parent_id = candidate.parent_chunk_id
        if parent_id is not None and parent_id in parents_by_id:
            if parent_id not in parent_groups:
                parent_first_pos[parent_id] = child_rank - 1
                parent_groups[parent_id] = []
            parent_groups[parent_id].append((child_rank, scored, candidate))
            continue

        if candidate.chunk_id in seen_chunks:
            continue
        seen_chunks.add(candidate.chunk_id)
        non_parent_entries.append((child_rank - 1, scored, candidate))

    entries: list[tuple[int, float, RetrievedChunk]] = []
    for parent_id, group in parent_groups.items():
        group_sorted = sorted(group, key=lambda item: -item[1].score)
        _, _, primary = group_sorted[0]
        parent = parents_by_id[parent_id]
        agg_score = _aggregate_parent_score(
            [s.score for _, s, _ in group_sorted],
            mode=parent_score_aggregation,
            child_ranks=[r for r, _, _ in group_sorted],
            rrf_k=rrf_k,
            is_rerank=True,
        )
        pre_item = pre_rerank_by_id.get(parent.id)
        rrf_score = pre_item.rrf_score if pre_item is not None else primary.rrf_score
        raw_rank = pre_item.raw_rank if pre_item is not None else (parent_first_pos[parent_id] + 1)
        entries.append(
            (
                parent_first_pos[parent_id],
                agg_score,
                RetrievedChunk(
                    chunk_id=parent.id,
                    source_chunk_id=primary.chunk_id,
                    parent_chunk_id=parent.id,
                    chunk_level="parent",
                    chunk_index=parent.chunk_index,
                    content=parent.content,
                    matched_excerpt=primary.content,
                    token_count=parent.token_count,
                    page_number=(
                        primary.page_number
                        if primary.page_number is not None
                        else parent.page_number
                    ),
                    section_path=(
                        primary.section_path
                        if primary.section_path is not None
                        else parent.section_path
                    ),
                    dense_score=primary.dense_score,
                    sparse_score=primary.sparse_score,
                    rrf_score=rrf_score,
                    rerank_score=agg_score,
                    raw_rank=raw_rank,
                    final_rank=1,
                    matched_child_count=len(group_sorted),
                    metadata_json=dict(primary.metadata_json),
                ),
            )
        )

    for pos, scored, candidate in non_parent_entries:
        pre_item = pre_rerank_by_id.get(candidate.chunk_id)
        raw_rank = pre_item.raw_rank if pre_item is not None else (pos + 1)
        entries.append(
            (
                pos,
                scored.score,
                RetrievedChunk(
                    chunk_id=candidate.chunk_id,
                    source_chunk_id=candidate.chunk_id,
                    parent_chunk_id=candidate.parent_chunk_id,
                    chunk_level=candidate.chunk_level,
                    chunk_index=candidate.chunk_index,
                    content=candidate.content,
                    matched_excerpt=None,
                    token_count=candidate.token_count,
                    page_number=candidate.page_number,
                    section_path=candidate.section_path,
                    dense_score=candidate.dense_score,
                    sparse_score=candidate.sparse_score,
                    rrf_score=candidate.rrf_score,
                    rerank_score=scored.score,
                    raw_rank=raw_rank,
                    final_rank=1,
                    matched_child_count=1,
                    metadata_json=dict(candidate.metadata_json),
                ),
            )
        )

    if parent_score_aggregation != "max":
        entries.sort(key=lambda item: (-item[1], item[0]))
    else:
        entries.sort(key=lambda item: item[0])

    results = [
        chunk.model_copy(update={"final_rank": final_rank})
        for final_rank, (_, _, chunk) in enumerate(entries[:limit], start=1)
    ]
    return RerankOutcome(
        chunks=results,
        applied=True,
        candidates_scored=len(child_pool),
        timed_out=False,
        input_tokens=rerank_result.input_tokens,
        output_tokens=rerank_result.output_tokens,
        cost_usd=rerank_result.cost_usd,
    )


async def apply_reranking(
    *,
    query: str,
    hydrated: Sequence[HydratedCandidate],
    top_k: int,
    use_reranker: bool,
    reranker: Reranker | None = None,
    return_k: int | None = None,
    pool_size: int,
    default_timeout_seconds: float,
    trace: TraceHandle | None = None,
    rerank_span_name: str = "rerank_llm",
    logger: structlog.stdlib.BoundLogger,
) -> RerankOutcome:
    """Rerank hydrated candidates directly and fall back to RRF order on errors/timeouts."""
    limit = return_k if return_k is not None else top_k
    if not hydrated:
        return RerankOutcome(
            chunks=[],
            applied=False,
            candidates_scored=0,
            timed_out=False,
        )

    if not use_reranker or reranker is None:
        return RerankOutcome(
            chunks=rrf_fallback(hydrated, limit),
            applied=False,
            candidates_scored=0,
            timed_out=False,
        )

    pool = list(hydrated[:pool_size])
    eff_timeout = resolve_rerank_timeout(reranker, default_timeout_seconds)
    try:
        async with asyncio.timeout(eff_timeout):
            rerank_result = await invoke_reranker(
                reranker,
                query=query,
                candidates=[
                    RerankCandidate(id=str(item.chunk_id), text=item.content) for item in pool
                ],
                top_k=min(limit, len(pool)),
                trace=trace,
                span_name=rerank_span_name,
            )
    except TimeoutError:
        logger.warning(
            "reranker_timeout_fallback",
            reranker_model=getattr(reranker, "model_name", None),
            timeout_seconds=eff_timeout,
            pool_size=len(pool),
        )
        return RerankOutcome(
            chunks=rrf_fallback(hydrated, limit),
            applied=False,
            candidates_scored=len(pool),
            timed_out=True,
        )
    except Exception as exc:
        logger.warning(
            "reranker_error_fallback",
            reranker_model=getattr(reranker, "model_name", None),
            pool_size=len(pool),
            error=str(exc),
        )
        return RerankOutcome(
            chunks=rrf_fallback(hydrated, limit),
            applied=False,
            candidates_scored=len(pool),
            timed_out=False,
        )

    by_id = {str(item.chunk_id): item for item in pool}
    results: list[RetrievedChunk] = []
    for scored in rerank_result.scores:
        candidate = by_id.get(scored.id)
        if candidate is None:
            continue
        results.append(
            RetrievedChunk(
                chunk_id=candidate.chunk_id,
                source_chunk_id=candidate.source_chunk_id,
                parent_chunk_id=candidate.parent_chunk_id,
                chunk_level=candidate.chunk_level,
                chunk_index=candidate.chunk_index,
                content=candidate.content,
                matched_excerpt=candidate.matched_excerpt,
                token_count=candidate.token_count,
                page_number=candidate.page_number,
                section_path=candidate.section_path,
                dense_score=candidate.dense_score,
                sparse_score=candidate.sparse_score,
                rrf_score=candidate.rrf_score,
                rerank_score=scored.score,
                raw_rank=candidate.raw_rank,
                final_rank=len(results) + 1,
                matched_child_count=candidate.matched_child_count,
                metadata_json=dict(candidate.metadata_json),
            )
        )
    return RerankOutcome(
        chunks=results,
        applied=True,
        candidates_scored=len(pool),
        timed_out=False,
        input_tokens=rerank_result.input_tokens,
        output_tokens=rerank_result.output_tokens,
        cost_usd=rerank_result.cost_usd,
    )
