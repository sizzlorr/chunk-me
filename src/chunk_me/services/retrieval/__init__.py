"""Hybrid dense + sparse (RRF) retrieval, parent-child hydration, and reranking."""

from chunk_me.services.retrieval.hydration import (
    ChunkLevel,
    FusedCandidate,
    HydratedCandidate,
    ParentChunkData,
    hydrate_parent_child_candidates,
)
from chunk_me.services.retrieval.service import (
    DEFAULT_RETRIEVAL_DEFAULTS,
    HybridRetrievalService,
    IndexNotFoundError,
    IndexNotReadyError,
    RetrievalDefaults,
)
from chunk_me.services.retrieval.sql import build_relaxed_or_query

__all__ = [
    "DEFAULT_RETRIEVAL_DEFAULTS",
    "ChunkLevel",
    "FusedCandidate",
    "HybridRetrievalService",
    "HydratedCandidate",
    "IndexNotFoundError",
    "IndexNotReadyError",
    "ParentChunkData",
    "RetrievalDefaults",
    "build_relaxed_or_query",
    "hydrate_parent_child_candidates",
]
