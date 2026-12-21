"""Parent-child hydration and sibling score aggregation helpers."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal
from uuid import UUID

from chunk_me.schemas.retrieval import ParentScoreAggregation

ChunkLevel = Literal["standard", "parent", "child"]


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
    metadata_json: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ParentChunkData:
    """Parent chunk metadata hydrated onto matched child candidates."""

    id: UUID
    chunk_index: int
    content: str
    token_count: int
    page_number: int | None
    section_path: str | None
    metadata_json: dict[str, Any] = field(default_factory=dict)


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
    metadata_json: dict[str, Any] = field(default_factory=dict)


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
                    metadata_json=dict(primary.metadata_json),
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
                    metadata_json=dict(candidate.metadata_json),
                ),
            )
        )

    if parent_score_aggregation != "max":
        entries.sort(key=lambda item: (-item[1], item[0]))
    else:
        entries.sort(key=lambda item: item[0])

    return [replace(item, raw_rank=rank) for rank, (_, _, item) in enumerate(entries, start=1)]
