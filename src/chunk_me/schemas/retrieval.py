"""Pydantic schemas for hybrid retrieval requests, chunks, and telemetry."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RetrieveRequest(BaseModel):
    """Query parameters submitted to ``POST /api/v1/documents/{document_id}/retrieve``."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=4000)
    index_id: UUID
    top_k: int = Field(default=5, ge=1, le=25)
    use_reranker: bool = True
    rrf_k: int = Field(default=60, ge=1, le=1000)

    @field_validator("query")
    @classmethod
    def validate_non_blank_query(cls, value: str) -> str:
        """Strip outer whitespace and reject blank search queries."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("query must not be blank")
        return stripped


class RetrievedChunk(BaseModel):
    """Single retrieved (and optionally parent-hydrated / reranked) chunk result."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: UUID
    source_chunk_id: UUID
    parent_chunk_id: UUID | None = None
    chunk_level: Literal["standard", "parent", "child"]
    chunk_index: int
    content: str
    matched_excerpt: str | None = None
    token_count: int
    page_number: int | None = None
    section_path: str | None = None
    dense_score: float | None = None
    sparse_score: float | None = None
    rrf_score: float
    rerank_score: float | None = None
    raw_rank: int = Field(ge=1)
    final_rank: int = Field(ge=1)


class RetrievalTelemetry(BaseModel):
    """Latency breakdown and candidate-funnel counts for a hybrid retrieval pass."""

    model_config = ConfigDict(extra="forbid")

    embed_ms: float
    db_search_ms: float
    rerank_ms: float
    total_ms: float
    dense_candidates: int
    sparse_candidates: int
    fused_candidates: int
    hydrated_candidates: int
    reranker_enabled: bool
    strategy: str


class RetrieveResponse(BaseModel):
    """Full response returned by hybrid retrieval endpoints and services."""

    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    index_id: UUID
    query: str
    chunks: list[RetrievedChunk]
    telemetry: RetrievalTelemetry
