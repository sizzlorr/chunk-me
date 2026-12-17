"""Hybrid dense + sparse (RRF) retrieval, parent-child hydration, and reranking."""

import asyncio
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal, cast
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import bindparam, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from chunk_me.core.logging import get_logger
from chunk_me.db.models import Chunk, Document, DocumentIndex
from chunk_me.observability import TraceHandle
from chunk_me.schemas.retrieval import (
    FtsMode,
    ParentScoreAggregation,
    RerankerModel,
    RerankTarget,
    RetrievalMode,
    RetrievalTelemetry,
    RetrievedChunk,
    RetrieveResponse,
)
from chunk_me.services.embeddings import EmbeddingProvider, EmbeddingServiceError
from chunk_me.services.reranker import (
    LLMListwiseReranker,
    RerankCandidate,
    Reranker,
    RerankerRegistry,
    RerankResult,
    RerankScore,
    TraceableReranker,
)

ChunkLevel = Literal["standard", "parent", "child"]
_SPARSE_OPERATORS = frozenset({"and", "or", "not"})


def build_relaxed_or_query(query_text: str) -> str:
    """Build an ``OR``-joined keyword query for fallback when strict FTS returns 0 hits."""
    raw_tokens = re.findall(r"[A-Za-z0-9_]+", query_text)
    filtered = [tok for tok in raw_tokens if tok.lower() not in _SPARSE_OPERATORS]
    long_tokens = [tok for tok in filtered if len(tok) >= 2]
    candidates = long_tokens if long_tokens else filtered

    deduped: list[str] = []
    seen: set[str] = set()
    for tok in candidates:
        lowered = tok.lower()
        if lowered not in seen:
            seen.add(lowered)
            deduped.append(tok)
            if len(deduped) >= 24:
                break
    return " OR ".join(deduped)


class IndexNotFoundError(LookupError):
    """Raised when the target document/index does not exist or is outside session scope."""


class IndexNotReadyError(RuntimeError):
    """Raised when retrieval targets an index whose status is not ``ready``."""


@dataclass(frozen=True, slots=True)
class FusedCandidate:
    """Raw chunk candidate produced by the PostgreSQL RRF hybrid query."""

    chunk_id: UUID
    parent_chunk_id: UUID | None
    chunk_level: ChunkLevel
    chunk_index: int
    content: str
    token_count: int
    page_number: int | None
    section_path: str | None
    dense_score: float | None
    sparse_score: float | None
    rrf_score: float


@dataclass(frozen=True, slots=True)
class ParentChunkData:
    """Parent chunk metadata hydrated onto matched child candidates."""

    id: UUID
    chunk_index: int
    content: str
    token_count: int
    page_number: int | None
    section_path: str | None


@dataclass(frozen=True, slots=True)
class HydratedCandidate:
    """Deduplicated candidate ready for cross-encoder reranking or final response."""

    chunk_id: UUID
    source_chunk_id: UUID
    parent_chunk_id: UUID | None
    chunk_level: ChunkLevel
    chunk_index: int
    content: str
    matched_excerpt: str | None
    token_count: int
    page_number: int | None
    section_path: str | None
    dense_score: float | None
    sparse_score: float | None
    rrf_score: float
    raw_rank: int
    matched_child_count: int = 1


@dataclass(frozen=True, slots=True)
class _RerankOutcome:
    """Internal reranking result with pool size and timeout observability."""

    chunks: list[RetrievedChunk]
    applied: bool
    candidates_scored: int
    timed_out: bool
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


def _aggregate_parent_score(
    scores: Sequence[float],
    *,
    mode: ParentScoreAggregation,
    child_ranks: Sequence[int],
    rrf_k: int = 60,
    is_rerank: bool = False,
) -> float:
    """Aggregate child scores belonging to the same parent chunk."""
    if not scores:
        return 0.0
    if mode == "max" or len(scores) == 1:
        return float(scores[0])
    if mode == "sum":
        return float(sum(scores))
    if is_rerank:
        return float(
            scores[0]
            + sum(
                score / (5.0 + rank)
                for score, rank in zip(scores[1:], child_ranks[1:], strict=True)
            )
        )
    return float(scores[0] + sum(0.5 / (rrf_k + rank) for rank in child_ranks[1:]))


def hydrate_parent_child_candidates(
    candidates: Sequence[FusedCandidate],
    parents_by_id: Mapping[UUID, ParentChunkData],
    *,
    parent_score_aggregation: ParentScoreAggregation = "max",
    rrf_k: int = 60,
) -> list[HydratedCandidate]:
    """Hydrate child hits with parent context and deduplicate by ``parent_chunk_id``.

    When ``parent_score_aggregation`` is ``"max"`` (default), preserves incoming RRF
    ordering and uses the highest-scoring matched child. ``"sum"`` and ``"rrf_bonus"``
    aggregate sibling child hits and re-sort parents by aggregated RRF score.
    """
    parent_groups: dict[UUID, list[tuple[int, FusedCandidate]]] = {}
    parent_first_pos: dict[UUID, int] = {}
    non_parent_entries: list[tuple[int, FusedCandidate]] = []
    seen_chunks: set[UUID] = set()

    for child_rank, candidate in enumerate(candidates, start=1):
        parent_id = candidate.parent_chunk_id
        if parent_id is not None and parent_id in parents_by_id:
            if parent_id not in parent_groups:
                parent_first_pos[parent_id] = child_rank - 1
                parent_groups[parent_id] = []
            parent_groups[parent_id].append((child_rank, candidate))
            continue

        if candidate.chunk_id in seen_chunks:
            continue
        seen_chunks.add(candidate.chunk_id)
        non_parent_entries.append((child_rank - 1, candidate))

    entries: list[tuple[int, float, HydratedCandidate]] = []
    for parent_id, group in parent_groups.items():
        group_sorted = sorted(group, key=lambda pair: -pair[1].rrf_score)
        _, primary = group_sorted[0]
        parent = parents_by_id[parent_id]
        agg_rrf = _aggregate_parent_score(
            [c.rrf_score for _, c in group_sorted],
            mode=parent_score_aggregation,
            child_ranks=[r for r, _ in group_sorted],
            rrf_k=rrf_k,
            is_rerank=False,
        )
        entries.append(
            (
                parent_first_pos[parent_id],
                agg_rrf,
                HydratedCandidate(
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
                    rrf_score=agg_rrf,
                    raw_rank=1,
                    matched_child_count=len(group_sorted),
                ),
            )
        )

    for pos, candidate in non_parent_entries:
        entries.append(
            (
                pos,
                candidate.rrf_score,
                HydratedCandidate(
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
                    raw_rank=1,
                    matched_child_count=1,
                ),
            )
        )

    if parent_score_aggregation != "max":
        entries.sort(key=lambda item: (-item[1], item[0]))
    else:
        entries.sort(key=lambda item: item[0])

    return [replace(item, raw_rank=rank) for rank, (_, _, item) in enumerate(entries, start=1)]


_DENSE_ONLY_SQL = """
WITH dense_candidates AS (
    SELECT
        id AS chunk_id,
        (1.0 - (embedding <=> CAST(:query_vec AS vector))) AS dense_score,
        ROW_NUMBER() OVER (
            ORDER BY (embedding <=> CAST(:query_vec AS vector)) ASC, id ASC
        ) AS dense_rank
    FROM chunks
    WHERE index_id = :index_id
      AND embedding IS NOT NULL
    ORDER BY (embedding <=> CAST(:query_vec AS vector)) ASC, id ASC
    LIMIT :candidate_k
)
SELECT
    c.id AS chunk_id,
    c.parent_chunk_id AS parent_chunk_id,
    c.chunk_level AS chunk_level,
    c.chunk_index AS chunk_index,
    c.content AS content,
    c.token_count AS token_count,
    c.page_number AS page_number,
    c.section_path AS section_path,
    d.dense_score AS dense_score,
    CAST(NULL AS double precision) AS sparse_score,
    (CAST(:dense_weight AS double precision) / (:rrf_k + d.dense_rank)) AS rrf_score
FROM dense_candidates d
JOIN chunks c ON c.id = d.chunk_id
ORDER BY d.dense_score DESC, c.chunk_index ASC
"""

_SPARSE_ONLY_SQL = """
WITH strict_sparse AS (
    SELECT
        id AS chunk_id,
        ts_rank_cd(
            tsv,
            websearch_to_tsquery('english', :query_text),
            CAST(:ts_norm AS integer)
        ) AS sparse_score,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank_cd(
                tsv,
                websearch_to_tsquery('english', :query_text),
                CAST(:ts_norm AS integer)
            ) DESC, id ASC
        ) AS sparse_rank
    FROM chunks
    WHERE index_id = :index_id
      AND embedding IS NOT NULL
      AND NOT CAST(:always_or AS boolean)
      AND tsv @@ websearch_to_tsquery('english', :query_text)
    ORDER BY ts_rank_cd(
        tsv,
        websearch_to_tsquery('english', :query_text),
        CAST(:ts_norm AS integer)
    ) DESC, id ASC
    LIMIT :candidate_k
),
relaxed_sparse AS (
    SELECT
        id AS chunk_id,
        ts_rank_cd(
            tsv,
            websearch_to_tsquery('english', :relaxed_query_text),
            CAST(:ts_norm AS integer)
        ) AS sparse_score,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank_cd(
                tsv,
                websearch_to_tsquery('english', :relaxed_query_text),
                CAST(:ts_norm AS integer)
            ) DESC, id ASC
        ) AS sparse_rank
    FROM chunks
    WHERE index_id = :index_id
      AND embedding IS NOT NULL
      AND (
          CAST(:always_or AS boolean)
          OR (
              CAST(:allow_or_fallback AS boolean)
              AND NOT EXISTS (SELECT 1 FROM strict_sparse)
          )
      )
      AND CAST(:relaxed_query_text AS text) <> ''
      AND tsv @@ websearch_to_tsquery('english', :relaxed_query_text)
    ORDER BY ts_rank_cd(
        tsv,
        websearch_to_tsquery('english', :relaxed_query_text),
        CAST(:ts_norm AS integer)
    ) DESC, id ASC
    LIMIT :candidate_k
),
sparse_candidates AS (
    SELECT chunk_id, sparse_score, sparse_rank FROM strict_sparse
    UNION ALL
    SELECT chunk_id, sparse_score, sparse_rank FROM relaxed_sparse
)
SELECT
    c.id AS chunk_id,
    c.parent_chunk_id AS parent_chunk_id,
    c.chunk_level AS chunk_level,
    c.chunk_index AS chunk_index,
    c.content AS content,
    c.token_count AS token_count,
    c.page_number AS page_number,
    c.section_path AS section_path,
    CAST(NULL AS double precision) AS dense_score,
    s.sparse_score AS sparse_score,
    (CAST(:sparse_weight AS double precision) / (:rrf_k + s.sparse_rank)) AS rrf_score
FROM sparse_candidates s
JOIN chunks c ON c.id = s.chunk_id
ORDER BY s.sparse_score DESC, c.chunk_index ASC
"""

_HYBRID_RRF_SQL = """
WITH dense_candidates AS (
    SELECT
        id AS chunk_id,
        (1.0 - (embedding <=> CAST(:query_vec AS vector))) AS dense_score,
        ROW_NUMBER() OVER (
            ORDER BY (embedding <=> CAST(:query_vec AS vector)) ASC, id ASC
        ) AS dense_rank
    FROM chunks
    WHERE index_id = :index_id
      AND embedding IS NOT NULL
    ORDER BY (embedding <=> CAST(:query_vec AS vector)) ASC, id ASC
    LIMIT :candidate_k
),
strict_sparse AS (
    SELECT
        id AS chunk_id,
        ts_rank_cd(
            tsv,
            websearch_to_tsquery('english', :query_text),
            CAST(:ts_norm AS integer)
        ) AS sparse_score,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank_cd(
                tsv,
                websearch_to_tsquery('english', :query_text),
                CAST(:ts_norm AS integer)
            ) DESC, id ASC
        ) AS sparse_rank
    FROM chunks
    WHERE index_id = :index_id
      AND embedding IS NOT NULL
      AND NOT CAST(:always_or AS boolean)
      AND tsv @@ websearch_to_tsquery('english', :query_text)
    ORDER BY ts_rank_cd(
        tsv,
        websearch_to_tsquery('english', :query_text),
        CAST(:ts_norm AS integer)
    ) DESC, id ASC
    LIMIT :candidate_k
),
relaxed_sparse AS (
    SELECT
        id AS chunk_id,
        ts_rank_cd(
            tsv,
            websearch_to_tsquery('english', :relaxed_query_text),
            CAST(:ts_norm AS integer)
        ) AS sparse_score,
        ROW_NUMBER() OVER (
            ORDER BY ts_rank_cd(
                tsv,
                websearch_to_tsquery('english', :relaxed_query_text),
                CAST(:ts_norm AS integer)
            ) DESC, id ASC
        ) AS sparse_rank
    FROM chunks
    WHERE index_id = :index_id
      AND embedding IS NOT NULL
      AND (
          CAST(:always_or AS boolean)
          OR (
              CAST(:allow_or_fallback AS boolean)
              AND NOT EXISTS (SELECT 1 FROM strict_sparse)
          )
      )
      AND CAST(:relaxed_query_text AS text) <> ''
      AND tsv @@ websearch_to_tsquery('english', :relaxed_query_text)
    ORDER BY ts_rank_cd(
        tsv,
        websearch_to_tsquery('english', :relaxed_query_text),
        CAST(:ts_norm AS integer)
    ) DESC, id ASC
    LIMIT :candidate_k
),
sparse_candidates AS (
    SELECT chunk_id, sparse_score, sparse_rank FROM strict_sparse
    UNION ALL
    SELECT chunk_id, sparse_score, sparse_rank FROM relaxed_sparse
),
fused AS (
    SELECT
        COALESCE(d.chunk_id, s.chunk_id) AS chunk_id,
        d.dense_score AS dense_score,
        s.sparse_score AS sparse_score,
        (
            COALESCE(CAST(:dense_weight AS double precision) / (:rrf_k + d.dense_rank), 0.0)
            + COALESCE(CAST(:sparse_weight AS double precision) / (:rrf_k + s.sparse_rank), 0.0)
        ) AS rrf_score
    FROM dense_candidates d
    FULL OUTER JOIN sparse_candidates s ON d.chunk_id = s.chunk_id
)
SELECT
    c.id AS chunk_id,
    c.parent_chunk_id AS parent_chunk_id,
    c.chunk_level AS chunk_level,
    c.chunk_index AS chunk_index,
    c.content AS content,
    c.token_count AS token_count,
    c.page_number AS page_number,
    c.section_path AS section_path,
    f.dense_score AS dense_score,
    f.sparse_score AS sparse_score,
    f.rrf_score AS rrf_score
FROM fused f
JOIN chunks c ON c.id = f.chunk_id
ORDER BY f.rrf_score DESC, COALESCE(f.dense_score, -1.0) DESC, c.chunk_index ASC
"""


class HybridRetrievalService:
    """Two-stage retrieval combining pgvector + PostgreSQL FTS RRF, hydration, and FlashRank."""

    def __init__(
        self,
        *,
        embedding_provider: EmbeddingProvider,
        embedding_providers: Mapping[str, EmbeddingProvider] | None = None,
        reranker: Reranker | None = None,
        reranker_registry: RerankerRegistry | None = None,
        candidate_multiplier: int = 4,
        min_candidates: int = 30,
        rerank_pool_multiplier: int = 3,
        min_rerank_pool: int = 20,
        rerank_timeout_seconds: float = 8.0,
    ) -> None:
        self._embedding_provider = embedding_provider
        self._embedding_providers: dict[str, EmbeddingProvider] = {
            "gemini": embedding_provider,
            **(dict(embedding_providers) if embedding_providers is not None else {}),
        }
        self._reranker = reranker
        self._reranker_registry = reranker_registry
        self._candidate_multiplier = max(1, candidate_multiplier)
        self._min_candidates = max(1, min_candidates)
        self._rerank_pool_multiplier = max(1, rerank_pool_multiplier)
        self._min_rerank_pool = max(1, min_rerank_pool)
        self._rerank_timeout_seconds = max(0.01, rerank_timeout_seconds)
        self._logger = get_logger(__name__)

    def resolve_default_reranker_model(self) -> str | None:
        """Return the configured default reranker model name, if any."""
        if self._reranker_registry is not None:
            return self._reranker_registry.default_model
        if self._reranker is not None:
            raw_model = getattr(self._reranker, "model_name", None)
            if isinstance(raw_model, str):
                return raw_model
        return None

    def resolve_default_llm_reranker_model(self) -> str | None:
        """Return the configured default LLM reranker model identifier, if any."""
        if self._reranker_registry is not None:
            return self._reranker_registry.default_llm_reranker_model
        if self._reranker is not None:
            raw_llm = getattr(self._reranker, "llm_model_id", None)
            if isinstance(raw_llm, str):
                return raw_llm
        return None

    def _resolve_reranker(
        self,
        reranker_model: RerankerModel | None,
        *,
        llm_reranker_model: str | None = None,
    ) -> Reranker | None:
        if self._reranker_registry is not None:
            try:
                return self._reranker_registry.resolve(
                    reranker_model,
                    llm_model_id=llm_reranker_model,
                )
            except ValueError as exc:
                self._logger.warning(
                    "reranker_resolve_failed",
                    reranker_model=reranker_model,
                    llm_reranker_model=llm_reranker_model,
                    error=str(exc),
                )
                return None
        if (
            self._reranker is not None
            and llm_reranker_model is not None
            and isinstance(self._reranker, LLMListwiseReranker)
        ):
            try:
                return self._reranker.with_model(llm_reranker_model)
            except ValueError as exc:
                self._logger.warning(
                    "reranker_resolve_failed",
                    reranker_model=reranker_model,
                    llm_reranker_model=llm_reranker_model,
                    error=str(exc),
                )
                return None
        return self._reranker

    async def retrieve(
        self,
        session: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        query: str,
        top_k: int = 5,
        use_reranker: bool = True,
        reranker_model: RerankerModel | None = None,
        llm_reranker_model: str | None = None,
        rrf_k: int = 60,
        retrieval_mode: RetrievalMode = "hybrid_rrf",
        dense_weight: float = 1.0,
        sparse_weight: float = 1.0,
        hydrate_parents: bool = True,
        rerank_target: RerankTarget = "child",
        parent_score_aggregation: ParentScoreAggregation = "max",
        fts_mode: FtsMode = "strict_with_or_fallback",
        fts_length_norm: bool = False,
        candidate_multiplier: int | None = None,
        min_candidates: int | None = None,
        rerank_pool_size: int | None = None,
        max_context_tokens: int | None = None,
        near_miss_k: int = 3,
        session_id: str | None = None,
        trace: TraceHandle | None = None,
        rerank_span_name: str = "rerank_llm",
    ) -> RetrieveResponse:
        """Execute hybrid/dense/sparse retrieval, parent hydration, and optional reranking."""
        total_started = time.perf_counter()

        index_row = await self._load_authorized_index(
            session,
            document_id=document_id,
            index_id=index_id,
            session_id=session_id,
        )
        provider = self._resolve_embedding_provider_for_index(index_row)

        if retrieval_mode == "sparse_only":
            query_vec: list[float] | None = None
            embed_ms = 0.0
        else:
            embed_started = time.perf_counter()
            query_vec = await provider.embed_query(query)
            embed_ms = (time.perf_counter() - embed_started) * 1000.0

        db_started = time.perf_counter()
        eff_near_miss_k = max(0, near_miss_k)
        fetch_k = top_k + eff_near_miss_k
        eff_mult = (
            max(1, candidate_multiplier)
            if candidate_multiplier is not None
            else self._candidate_multiplier
        )
        eff_min = max(1, min_candidates) if min_candidates is not None else self._min_candidates
        candidate_k = max(top_k * eff_mult, eff_min)
        fused_candidates = await self._execute_retrieval_query(
            session,
            index_id=index_id,
            query_text=query,
            query_vec=query_vec,
            candidate_k=candidate_k,
            rrf_k=rrf_k,
            retrieval_mode=retrieval_mode,
            dense_weight=dense_weight,
            sparse_weight=sparse_weight,
            fts_mode=fts_mode,
            fts_length_norm=fts_length_norm,
            embedding_dimensions=provider.dimensions,
        )
        parent_ids = (
            {item.parent_chunk_id for item in fused_candidates if item.parent_chunk_id is not None}
            if hydrate_parents
            else set()
        )
        parents_by_id = await self._fetch_parents(session, parent_ids)
        hydrated = hydrate_parent_child_candidates(
            fused_candidates,
            parents_by_id,
            parent_score_aggregation=parent_score_aggregation,
            rrf_k=rrf_k,
        )
        db_search_ms = (time.perf_counter() - db_started) * 1000.0

        active_reranker = (
            self._resolve_reranker(
                reranker_model,
                llm_reranker_model=llm_reranker_model,
            )
            if use_reranker
            else None
        )
        reranker_active = bool(use_reranker and active_reranker is not None)
        rerank_started = time.perf_counter()
        if reranker_active and hydrate_parents and parents_by_id and rerank_target == "child":
            rerank_outcome = await self._apply_child_rerank_then_hydrate(
                query=query,
                fused_candidates=fused_candidates,
                parents_by_id=parents_by_id,
                pre_rerank_hydrated=hydrated,
                top_k=top_k,
                return_k=fetch_k,
                reranker=active_reranker,
                rerank_pool_size=rerank_pool_size,
                parent_score_aggregation=parent_score_aggregation,
                rrf_k=rrf_k,
                trace=trace,
                rerank_span_name=rerank_span_name,
            )
        else:
            rerank_outcome = await self._apply_reranking(
                query=query,
                hydrated=hydrated,
                top_k=top_k,
                return_k=fetch_k,
                use_reranker=reranker_active,
                reranker=active_reranker,
                rerank_pool_size=rerank_pool_size,
                trace=trace,
                rerank_span_name=rerank_span_name,
            )
        ranked_chunks = rerank_outcome.chunks
        rerank_ms = (
            (time.perf_counter() - rerank_started) * 1000.0 if reranker_active and hydrated else 0.0
        )

        final_chunks = ranked_chunks[:top_k]
        near_miss_chunks = (
            ranked_chunks[top_k : top_k + eff_near_miss_k] if eff_near_miss_k > 0 else []
        )

        if max_context_tokens is not None and final_chunks:
            budgeted = self._apply_context_token_budget(
                final_chunks,
                max_context_tokens=max_context_tokens,
            )
            if eff_near_miss_k > 0 and len(budgeted) < len(final_chunks):
                budget_overflow = final_chunks[len(budgeted) :]
                near_miss_chunks = [*budget_overflow, *near_miss_chunks][:eff_near_miss_k]
            final_chunks = budgeted

        total_ms = (time.perf_counter() - total_started) * 1000.0
        dense_count = sum(1 for item in fused_candidates if item.dense_score is not None)
        sparse_count = sum(1 for item in fused_candidates if item.sparse_score is not None)
        context_tokens = sum(chunk.token_count for chunk in final_chunks)
        eff_reranker_model, reranker_max_length, eff_llm_reranker_model = (
            self._get_reranker_metadata(active_reranker)
            if reranker_active and rerank_outcome.candidates_scored > 0
            else (None, None, None)
        )
        hydration_enabled = bool(hydrate_parents and index_row.strategy == "parent_child")

        telemetry = RetrievalTelemetry(
            embed_ms=round(embed_ms, 2),
            db_search_ms=round(db_search_ms, 2),
            rerank_ms=round(rerank_ms, 2),
            total_ms=round(total_ms, 2),
            dense_candidates=dense_count,
            sparse_candidates=sparse_count,
            fused_candidates=len(fused_candidates),
            hydrated_candidates=len(hydrated),
            reranker_enabled=rerank_outcome.applied,
            rerank_candidates=rerank_outcome.candidates_scored,
            reranker_model=eff_reranker_model,
            llm_reranker_model=eff_llm_reranker_model,
            reranker_max_length=reranker_max_length,
            rerank_timed_out=rerank_outcome.timed_out,
            rerank_input_tokens=rerank_outcome.input_tokens,
            rerank_output_tokens=rerank_outcome.output_tokens,
            rerank_cost_usd=rerank_outcome.cost_usd,
            strategy=index_row.strategy,
            retrieval_mode=retrieval_mode,
            hydration_enabled=hydration_enabled,
            context_tokens=context_tokens,
        )
        return RetrieveResponse(
            document_id=document_id,
            index_id=index_id,
            query=query,
            chunks=final_chunks,
            near_miss_chunks=near_miss_chunks,
            telemetry=telemetry,
        )

    async def ensure_index_ready(
        self,
        session: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        session_id: str | None,
    ) -> DocumentIndex:
        """Verify document/index session access and ensure ``status == 'ready'``."""
        return await self._load_authorized_index(
            session,
            document_id=document_id,
            index_id=index_id,
            session_id=session_id,
        )

    async def _load_authorized_index(
        self,
        session: AsyncSession,
        *,
        document_id: UUID,
        index_id: UUID,
        session_id: str | None,
    ) -> DocumentIndex:
        stmt = (
            select(DocumentIndex)
            .join(Document, DocumentIndex.document_id == Document.id)
            .where(
                DocumentIndex.id == index_id,
                DocumentIndex.document_id == document_id,
            )
        )
        if session_id is not None:
            stmt = stmt.where(Document.is_demo.is_(True) | (Document.session_id == session_id))

        index_row = await session.scalar(stmt)
        if index_row is None:
            raise IndexNotFoundError(f"Index {index_id} for document {document_id} was not found.")
        if index_row.status != "ready":
            raise IndexNotReadyError(
                f"Index {index_id} is not ready for retrieval (status={index_row.status})."
            )
        return index_row

    def _resolve_embedding_provider_for_index(self, index_row: DocumentIndex) -> EmbeddingProvider:
        raw_provider = (
            index_row.config.get("embedding_provider", "gemini")
            if isinstance(index_row.config, Mapping)
            else "gemini"
        )
        provider_name = str(raw_provider or "gemini")
        provider = self._embedding_providers.get(provider_name)
        if provider is None:
            raise EmbeddingServiceError(f"Embedding provider '{provider_name}' is not configured.")
        return provider

    async def _execute_retrieval_query(
        self,
        session: AsyncSession,
        *,
        index_id: UUID,
        query_text: str,
        query_vec: list[float] | None,
        candidate_k: int,
        rrf_k: int,
        retrieval_mode: RetrievalMode = "hybrid_rrf",
        dense_weight: float = 1.0,
        sparse_weight: float = 1.0,
        fts_mode: FtsMode = "strict_with_or_fallback",
        fts_length_norm: bool = False,
        embedding_dimensions: int | None = None,
    ) -> list[FusedCandidate]:
        always_or = fts_mode == "always_or"
        allow_or_fallback = fts_mode != "strict_only"
        relaxed_query_text = "" if fts_mode == "strict_only" else build_relaxed_or_query(query_text)
        ts_norm = 1 if fts_length_norm else 0
        vector_dims = embedding_dimensions or self._embedding_provider.dimensions

        if retrieval_mode == "dense_only":
            assert query_vec is not None
            stmt = text(_DENSE_ONLY_SQL).bindparams(
                bindparam("query_vec", type_=Vector(vector_dims)),
            )
            params: dict[str, object] = {
                "index_id": index_id,
                "query_vec": query_vec,
                "candidate_k": candidate_k,
                "rrf_k": rrf_k,
                "dense_weight": dense_weight,
            }
        elif retrieval_mode == "sparse_only":
            stmt = text(_SPARSE_ONLY_SQL)
            params = {
                "index_id": index_id,
                "query_text": query_text,
                "relaxed_query_text": relaxed_query_text,
                "candidate_k": candidate_k,
                "rrf_k": rrf_k,
                "sparse_weight": sparse_weight,
                "always_or": always_or,
                "allow_or_fallback": allow_or_fallback,
                "ts_norm": ts_norm,
            }
        else:
            assert query_vec is not None
            stmt = text(_HYBRID_RRF_SQL).bindparams(
                bindparam("query_vec", type_=Vector(vector_dims)),
            )
            params = {
                "index_id": index_id,
                "query_text": query_text,
                "relaxed_query_text": relaxed_query_text,
                "query_vec": query_vec,
                "candidate_k": candidate_k,
                "rrf_k": rrf_k,
                "dense_weight": dense_weight,
                "sparse_weight": sparse_weight,
                "always_or": always_or,
                "allow_or_fallback": allow_or_fallback,
                "ts_norm": ts_norm,
            }

        result = await session.execute(stmt, params)
        rows = result.mappings().all()
        return [
            FusedCandidate(
                chunk_id=UUID(str(row["chunk_id"])),
                parent_chunk_id=(
                    UUID(str(row["parent_chunk_id"]))
                    if row["parent_chunk_id"] is not None
                    else None
                ),
                chunk_level=cast(ChunkLevel, str(row["chunk_level"])),
                chunk_index=int(row["chunk_index"]),
                content=str(row["content"]),
                token_count=int(row["token_count"]),
                page_number=int(row["page_number"]) if row["page_number"] is not None else None,
                section_path=(
                    str(row["section_path"]) if row["section_path"] is not None else None
                ),
                dense_score=float(row["dense_score"]) if row["dense_score"] is not None else None,
                sparse_score=(
                    float(row["sparse_score"]) if row["sparse_score"] is not None else None
                ),
                rrf_score=float(row["rrf_score"]),
            )
            for row in rows
        ]

    async def _fetch_parents(
        self,
        session: AsyncSession,
        parent_ids: set[UUID],
    ) -> dict[UUID, ParentChunkData]:
        if not parent_ids:
            return {}
        stmt = select(Chunk).where(Chunk.id.in_(parent_ids))
        parent_rows = await session.scalars(stmt)
        return {
            row.id: ParentChunkData(
                id=row.id,
                chunk_index=row.chunk_index,
                content=row.content,
                token_count=row.token_count,
                page_number=row.page_number,
                section_path=row.section_path,
            )
            for row in parent_rows
        }

    @staticmethod
    def _rrf_fallback(hydrated: Sequence[HydratedCandidate], top_k: int) -> list[RetrievedChunk]:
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
            )
            for item in hydrated[:top_k]
        ]

    @staticmethod
    def _apply_context_token_budget(
        chunks: Sequence[RetrievedChunk],
        *,
        max_context_tokens: int,
    ) -> list[RetrievedChunk]:
        budgeted: list[RetrievedChunk] = []
        running_tokens = 0
        for idx, chunk in enumerate(chunks):
            if idx == 0 or running_tokens + chunk.token_count <= max_context_tokens:
                budgeted.append(chunk.model_copy(update={"final_rank": len(budgeted) + 1}))
                running_tokens += chunk.token_count
            else:
                break
        return budgeted

    def _resolve_rerank_pool_size(
        self,
        *,
        top_k: int,
        rerank_pool_size: int | None,
    ) -> int:
        if rerank_pool_size is not None:
            return max(1, rerank_pool_size)
        return max(top_k * self._rerank_pool_multiplier, self._min_rerank_pool)

    def _get_reranker_metadata(
        self,
        reranker: Reranker | None = None,
    ) -> tuple[str | None, int | None, str | None]:
        target = reranker if reranker is not None else self._reranker
        if target is None:
            return None, None, None
        raw_model = getattr(target, "model_name", None)
        raw_max_len = getattr(target, "max_length", None)
        raw_llm_model = getattr(target, "llm_model_id", None)
        model_name = raw_model if isinstance(raw_model, str) else None
        max_length = (
            raw_max_len
            if isinstance(raw_max_len, int) and not isinstance(raw_max_len, bool)
            else None
        )
        llm_model_id = raw_llm_model if isinstance(raw_llm_model, str) else None
        return model_name, max_length, llm_model_id

    def _resolve_rerank_timeout(self, reranker: Reranker) -> float:
        raw_timeout = getattr(reranker, "timeout_seconds", None)
        if isinstance(raw_timeout, int | float) and not isinstance(raw_timeout, bool):
            return max(0.01, float(raw_timeout))
        return self._rerank_timeout_seconds

    async def _invoke_reranker(
        self,
        reranker: Reranker,
        *,
        query: str,
        candidates: Sequence[RerankCandidate],
        top_k: int,
        trace: TraceHandle | None,
        span_name: str,
    ) -> RerankResult:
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

    async def _apply_child_rerank_then_hydrate(
        self,
        *,
        query: str,
        fused_candidates: Sequence[FusedCandidate],
        parents_by_id: Mapping[UUID, ParentChunkData],
        pre_rerank_hydrated: Sequence[HydratedCandidate],
        top_k: int,
        return_k: int | None = None,
        reranker: Reranker | None = None,
        rerank_pool_size: int | None = None,
        parent_score_aggregation: ParentScoreAggregation = "max",
        rrf_k: int = 60,
        trace: TraceHandle | None = None,
        rerank_span_name: str = "rerank_llm",
    ) -> _RerankOutcome:
        limit = return_k if return_k is not None else top_k
        active_reranker = reranker if reranker is not None else self._reranker
        if not fused_candidates or active_reranker is None:
            return _RerankOutcome(
                chunks=self._rrf_fallback(pre_rerank_hydrated, limit),
                applied=False,
                candidates_scored=0,
                timed_out=False,
            )

        pool_size = self._resolve_rerank_pool_size(
            top_k=top_k,
            rerank_pool_size=rerank_pool_size,
        )
        child_pool = list(fused_candidates[:pool_size])
        eff_timeout = self._resolve_rerank_timeout(active_reranker)
        try:
            async with asyncio.timeout(eff_timeout):
                rerank_result = await self._invoke_reranker(
                    active_reranker,
                    query=query,
                    candidates=[
                        RerankCandidate(id=str(item.chunk_id), text=item.content)
                        for item in child_pool
                    ],
                    top_k=len(child_pool),
                    trace=trace,
                    span_name=rerank_span_name,
                )
        except TimeoutError:
            self._logger.warning(
                "reranker_timeout_fallback",
                reranker_model=getattr(active_reranker, "model_name", None),
                timeout_seconds=eff_timeout,
                pool_size=len(child_pool),
            )
            return _RerankOutcome(
                chunks=self._rrf_fallback(pre_rerank_hydrated, limit),
                applied=False,
                candidates_scored=len(child_pool),
                timed_out=True,
            )
        except Exception as exc:
            self._logger.warning(
                "reranker_error_fallback",
                reranker_model=getattr(active_reranker, "model_name", None),
                pool_size=len(child_pool),
                error=str(exc),
            )
            return _RerankOutcome(
                chunks=self._rrf_fallback(pre_rerank_hydrated, limit),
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
            raw_rank = (
                pre_item.raw_rank if pre_item is not None else (parent_first_pos[parent_id] + 1)
            )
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
        return _RerankOutcome(
            chunks=results,
            applied=True,
            candidates_scored=len(child_pool),
            timed_out=False,
            input_tokens=rerank_result.input_tokens,
            output_tokens=rerank_result.output_tokens,
            cost_usd=rerank_result.cost_usd,
        )

    async def _apply_reranking(
        self,
        *,
        query: str,
        hydrated: list[HydratedCandidate],
        top_k: int,
        use_reranker: bool,
        reranker: Reranker | None = None,
        return_k: int | None = None,
        rerank_pool_size: int | None = None,
        trace: TraceHandle | None = None,
        rerank_span_name: str = "rerank_llm",
    ) -> _RerankOutcome:
        limit = return_k if return_k is not None else top_k
        active_reranker = reranker if reranker is not None else self._reranker
        if not hydrated:
            return _RerankOutcome(
                chunks=[],
                applied=False,
                candidates_scored=0,
                timed_out=False,
            )

        if not use_reranker or active_reranker is None:
            return _RerankOutcome(
                chunks=self._rrf_fallback(hydrated, limit),
                applied=False,
                candidates_scored=0,
                timed_out=False,
            )

        pool_size = self._resolve_rerank_pool_size(
            top_k=top_k,
            rerank_pool_size=rerank_pool_size,
        )
        pool = hydrated[:pool_size]
        eff_timeout = self._resolve_rerank_timeout(active_reranker)
        try:
            async with asyncio.timeout(eff_timeout):
                rerank_result = await self._invoke_reranker(
                    active_reranker,
                    query=query,
                    candidates=[
                        RerankCandidate(id=str(item.chunk_id), text=item.content) for item in pool
                    ],
                    top_k=min(limit, len(pool)),
                    trace=trace,
                    span_name=rerank_span_name,
                )
        except TimeoutError:
            self._logger.warning(
                "reranker_timeout_fallback",
                reranker_model=getattr(active_reranker, "model_name", None),
                timeout_seconds=eff_timeout,
                pool_size=len(pool),
            )
            return _RerankOutcome(
                chunks=self._rrf_fallback(hydrated, limit),
                applied=False,
                candidates_scored=len(pool),
                timed_out=True,
            )
        except Exception as exc:
            self._logger.warning(
                "reranker_error_fallback",
                reranker_model=getattr(active_reranker, "model_name", None),
                pool_size=len(pool),
                error=str(exc),
            )
            return _RerankOutcome(
                chunks=self._rrf_fallback(hydrated, limit),
                applied=False,
                candidates_scored=len(pool),
                timed_out=False,
            )

        by_id = {str(item.chunk_id): item for item in pool}
        results: list[RetrievedChunk] = []
        for final_rank, scored in enumerate(rerank_result.scores, start=1):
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
                    final_rank=final_rank,
                    matched_child_count=candidate.matched_child_count,
                )
            )
        return _RerankOutcome(
            chunks=results,
            applied=True,
            candidates_scored=len(pool),
            timed_out=False,
            input_tokens=rerank_result.input_tokens,
            output_tokens=rerank_result.output_tokens,
            cost_usd=rerank_result.cost_usd,
        )
