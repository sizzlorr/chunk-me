"""Pydantic schemas for hybrid retrieval requests, chunks, and telemetry."""

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from chunk_me.core.model_catalog import FlashRankModel as FlashRankModel
from chunk_me.core.model_catalog import RerankerModel as RerankerModel
from chunk_me.core.model_catalog import get_model_spec

RetrievalMode = Literal["hybrid_rrf", "dense_only", "sparse_only"]
FtsMode = Literal["strict_only", "strict_with_or_fallback", "always_or"]
RerankTarget = Literal["child", "parent"]
ParentScoreAggregation = Literal["max", "sum", "rrf_bonus"]


class RetrieveRequest(BaseModel):
    """Query parameters submitted to ``POST /api/v1/documents/{document_id}/retrieve``."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=4000)
    index_id: UUID
    top_k: int = Field(default=5, ge=1, le=25)
    use_reranker: bool = True
    reranker_model: RerankerModel | None = None
    llm_reranker_model: str | None = Field(default=None, max_length=128)
    rrf_k: int = Field(default=60, ge=1, le=1000)
    retrieval_mode: RetrievalMode = "hybrid_rrf"
    dense_weight: float = Field(default=1.0, ge=0.0, le=10.0)
    sparse_weight: float = Field(default=1.0, ge=0.0, le=10.0)
    hydrate_parents: bool = True
    rerank_target: RerankTarget = "child"
    parent_score_aggregation: ParentScoreAggregation = "max"
    fts_mode: FtsMode = "strict_with_or_fallback"
    fts_length_norm: bool = False
    candidate_multiplier: int | None = Field(default=None, ge=1, le=20)
    min_candidates: int | None = Field(default=None, ge=5, le=200)
    rerank_pool_size: int | None = Field(default=None, ge=1, le=200)
    max_context_tokens: int | None = Field(default=None, ge=64, le=128_000)

    @field_validator("query")
    @classmethod
    def validate_non_blank_query(cls, value: str) -> str:
        """Strip outer whitespace and reject blank search queries."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("query must not be blank")
        return stripped

    @field_validator("llm_reranker_model")
    @classmethod
    def validate_llm_reranker_model(cls, value: str | None) -> str | None:
        """Ensure an explicit LLM reranker model belongs to ``MODEL_CATALOG``."""
        if value is not None and get_model_spec(value) is None:
            raise ValueError(f"Unsupported llm_reranker_model '{value}'.")
        return value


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
    matched_child_count: int = Field(default=1, ge=1)
    metadata_json: dict[str, Any] = Field(default_factory=dict)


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
    rerank_candidates: int = 0
    reranker_model: str | None = None
    llm_reranker_model: str | None = None
    reranker_max_length: int | None = None
    rerank_timed_out: bool = False
    rerank_input_tokens: int = 0
    rerank_output_tokens: int = 0
    rerank_cost_usd: float = 0.0
    strategy: str
    retrieval_mode: RetrievalMode = "hybrid_rrf"
    hydration_enabled: bool = True
    context_tokens: int = 0


class RetrieveResponse(BaseModel):
    """Full response returned by hybrid retrieval endpoints and services."""

    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    index_id: UUID
    query: str
    chunks: list[RetrievedChunk]
    near_miss_chunks: list[RetrievedChunk] = Field(default_factory=list)
    telemetry: RetrievalTelemetry
