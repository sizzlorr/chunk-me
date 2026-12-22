"""Pydantic schemas for the Dual-Mode Arena, model catalog, and run history."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from chunk_me.core.model_catalog import get_model_spec
from chunk_me.schemas.evals import ArenaEvalResult
from chunk_me.schemas.retrieval import (
    FtsMode,
    ParentScoreAggregation,
    RerankerModel,
    RerankTarget,
    RetrievalMode,
    RetrievalTelemetry,
    RetrievedChunk,
)

ArenaMode = Literal["model_comparison", "strategy_comparison", "ablation"]
ArenaSide = Literal["a", "b"]
ContextOrder = Literal["relevance", "document_order", "lost_in_middle"]
InstructionsFilter = Literal["all", "baseline", "prompted"]

MAX_CUSTOM_INSTRUCTIONS_CHARS = 2000


def _normalize_instructions(value: str | None) -> str | None:
    """Strip outer whitespace and collapse blank custom instructions to ``None``."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class ModelCatalogItem(BaseModel):
    """Allowlisted model entry exposed by ``GET /api/v1/models``."""

    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    provider: Literal["gemini", "openrouter"]
    input_cost_per_1m: float
    output_cost_per_1m: float
    context_window: int
    available: bool
    supports_temperature: bool = True


class SidePipelineConfig(BaseModel):
    """Per-side retrieval, prompt/context, and generation settings for Arena A/B ablations."""

    model_config = ConfigDict(extra="forbid")

    retrieval_mode: RetrievalMode = "hybrid_rrf"
    use_reranker: bool = True
    reranker_model: RerankerModel | None = None
    llm_reranker_model: str | None = Field(default=None, max_length=128)
    top_k: int = Field(default=5, ge=1, le=25)
    max_context_tokens: int | None = Field(default=None, ge=64, le=128_000)
    hydrate_parents: bool = True
    rerank_target: RerankTarget = "child"
    parent_score_aggregation: ParentScoreAggregation = "max"
    rrf_k: int = Field(default=60, ge=1, le=1000)
    dense_weight: float = Field(default=1.0, ge=0.0, le=10.0)
    sparse_weight: float = Field(default=1.0, ge=0.0, le=10.0)
    fts_mode: FtsMode = "strict_with_or_fallback"
    fts_length_norm: bool = False
    candidate_multiplier: int | None = Field(default=None, ge=1, le=20)
    min_candidates: int | None = Field(default=None, ge=5, le=200)
    rerank_pool_size: int | None = Field(default=None, ge=1, le=200)

    strict_citations: bool = True
    context_order: ContextOrder = "relevance"
    include_metadata_headers: bool = True
    use_custom_instructions: bool = True
    custom_instructions: str | None = Field(default=None, max_length=MAX_CUSTOM_INSTRUCTIONS_CHARS)

    temperature: float = Field(default=0.2, ge=0.0, le=1.5)
    max_tokens: int = Field(default=2048, ge=64, le=8192)

    @field_validator("custom_instructions")
    @classmethod
    def normalize_custom_instructions(cls, value: str | None) -> str | None:
        """Trim outer whitespace and convert empty overrides to ``None``."""
        return _normalize_instructions(value)

    @field_validator("llm_reranker_model")
    @classmethod
    def validate_llm_reranker_model(cls, value: str | None) -> str | None:
        """Ensure an explicit LLM reranker model belongs to ``MODEL_CATALOG``."""
        if value is not None and get_model_spec(value) is None:
            raise ValueError(f"Unsupported llm_reranker_model '{value}'.")
        return value

    def retrieval_key(self) -> tuple[object, ...]:
        """Return an equality key covering all retrieval and context-ordering fields."""
        return (
            self.retrieval_mode,
            self.use_reranker,
            self.reranker_model,
            self.llm_reranker_model if self.reranker_model == "llm_listwise" else None,
            self.top_k,
            self.max_context_tokens,
            self.hydrate_parents,
            self.rerank_target,
            self.parent_score_aggregation,
            self.rrf_k,
            self.dense_weight,
            self.sparse_weight,
            self.fts_mode,
            self.fts_length_norm,
            self.candidate_multiplier,
            self.min_candidates,
            self.rerank_pool_size,
            self.context_order,
        )


class ArenaStreamRequest(BaseModel):
    """Request payload submitted to ``POST /api/v1/arena/stream``."""

    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    mode: ArenaMode
    query: str = Field(min_length=1, max_length=4000)
    index_a_id: UUID
    index_b_id: UUID | None = None
    model_a: str = Field(min_length=1, max_length=128)
    model_b: str | None = Field(default=None, max_length=128)
    top_k: int = Field(default=5, ge=1, le=25)
    use_reranker: bool = True
    rrf_k: int = Field(default=60, ge=1, le=1000)
    temperature: float = Field(default=0.2, ge=0.0, le=1.5)
    judge_model: str | None = Field(default=None, max_length=128)
    run_eval: bool = True
    expect_abstention: bool = False
    custom_instructions: str | None = Field(default=None, max_length=MAX_CUSTOM_INSTRUCTIONS_CHARS)
    config_a: SidePipelineConfig | None = None
    config_b: SidePipelineConfig | None = None
    batch_id: str | None = Field(default=None, max_length=64)
    batch_index: int | None = Field(default=None, ge=0, le=1000)
    batch_size: int | None = Field(default=None, ge=1, le=1000)

    @field_validator("custom_instructions")
    @classmethod
    def normalize_request_custom_instructions(cls, value: str | None) -> str | None:
        """Trim outer whitespace and collapse blank document instructions to ``None``."""
        return _normalize_instructions(value)

    def resolved_configs(self) -> tuple[SidePipelineConfig, SidePipelineConfig]:
        """Return concrete ``(config_a, config_b)`` falling back to top-level defaults."""
        default_cfg = SidePipelineConfig(
            top_k=self.top_k,
            use_reranker=self.use_reranker,
            rrf_k=self.rrf_k,
            temperature=self.temperature,
        )
        return (self.config_a or default_cfg, self.config_b or default_cfg)

    @field_validator("query")
    @classmethod
    def validate_non_blank_query(cls, value: str) -> str:
        """Strip outer whitespace and reject blank Arena queries."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("query must not be blank")
        return stripped

    @model_validator(mode="after")
    def validate_mode_and_models(self) -> "ArenaStreamRequest":
        """Validate mode-specific index/model pairing against the curated catalog."""
        if get_model_spec(self.model_a) is None:
            raise ValueError(f"Unsupported model_a '{self.model_a}'.")
        if self.judge_model is not None and get_model_spec(self.judge_model) is None:
            raise ValueError(f"Unsupported judge_model '{self.judge_model}'.")

        if self.mode == "model_comparison":
            if not self.model_b or get_model_spec(self.model_b) is None:
                raise ValueError(
                    f"model_comparison requires a valid allowlisted model_b (got {self.model_b!r})."
                )
            self.index_b_id = None
            if self.config_a is not None and self.config_b is None:
                self.config_b = self.config_a.model_copy(deep=True)
            elif self.config_b is not None and self.config_a is None:
                self.config_a = self.config_b.model_copy(deep=True)
            elif (
                self.config_a is not None
                and self.config_b is not None
                and self.config_a != self.config_b
            ):
                raise ValueError(
                    "model_comparison requires identical pipeline configs for both sides."
                )
        elif self.mode == "strategy_comparison":
            if self.index_b_id is None:
                raise ValueError("strategy_comparison requires index_b_id.")
            if self.index_b_id == self.index_a_id:
                raise ValueError("strategy_comparison requires two distinct index IDs.")
            if self.model_b is None:
                self.model_b = self.model_a
            elif self.model_b != self.model_a:
                raise ValueError(
                    "strategy_comparison requires a single shared model "
                    "(model_b must match model_a)."
                )
            if self.config_a is not None and self.config_b is None:
                self.config_b = self.config_a.model_copy(deep=True)
            elif self.config_b is not None and self.config_a is None:
                self.config_a = self.config_b.model_copy(deep=True)
            elif (
                self.config_a is not None
                and self.config_b is not None
                and self.config_a != self.config_b
            ):
                raise ValueError(
                    "strategy_comparison requires identical pipeline configs for both sides."
                )
        else:
            if self.index_b_id is None:
                self.index_b_id = self.index_a_id
            elif self.index_b_id != self.index_a_id:
                raise ValueError(
                    "ablation mode requires a single shared index "
                    "(index_b_id must match index_a_id)."
                )
            if self.model_b is None:
                self.model_b = self.model_a
            elif self.model_b != self.model_a:
                raise ValueError(
                    "ablation mode requires a single shared model (model_b must match model_a)."
                )

        return self


class SideMetrics(BaseModel):
    """Execution timing, token counts, cost, and error state for one Arena side."""

    model_config = ConfigDict(extra="forbid")

    side: ArenaSide
    model: str
    ttft_ms: float | None = None
    total_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    error: str | None = None
    finish_reason: str | None = None


class RetrievalSnapshot(BaseModel):
    """Persisted retrieval chunks and telemetry emitted over SSE and stored on ``ArenaRun``."""

    model_config = ConfigDict(extra="forbid")

    chunks: list[RetrievedChunk]
    near_miss_chunks: list[RetrievedChunk] = Field(default_factory=list)
    telemetry: RetrievalTelemetry


class ArenaRetrySideRequest(BaseModel):
    """Request payload submitted to ``POST /api/v1/arena/runs/{run_id}/retry-side``."""

    model_config = ConfigDict(extra="forbid")

    side: ArenaSide
    model: str | None = Field(default=None, max_length=128)
    temperature: float | None = Field(default=None, ge=0.0, le=1.5)
    judge_model: str | None = Field(default=None, max_length=128)
    run_eval: bool | None = None
    expect_abstention: bool | None = None
    config: SidePipelineConfig | None = None

    @model_validator(mode="after")
    def validate_optional_model(self) -> "ArenaRetrySideRequest":
        """Ensure an explicit override model belongs to ``MODEL_CATALOG``."""
        if self.model is not None and get_model_spec(self.model) is None:
            raise ValueError(f"Unsupported model '{self.model}'.")
        if self.judge_model is not None and get_model_spec(self.judge_model) is None:
            raise ValueError(f"Unsupported judge_model '{self.judge_model}'.")
        return self


class ArenaRunRead(BaseModel):
    """Persisted single-turn Arena run returned by ``GET /api/v1/arena/runs``."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    mode: ArenaMode
    query: str
    index_a_id: UUID
    index_b_id: UUID | None = None
    model_a: str
    model_b: str
    retrieval_a: RetrievalSnapshot
    retrieval_b: RetrievalSnapshot | None = None
    response_a: str
    response_b: str
    metrics_a: SideMetrics
    metrics_b: SideMetrics
    eval_result: ArenaEvalResult | None = None
    config_a: SidePipelineConfig | None = None
    config_b: SidePipelineConfig | None = None
    batch_id: str | None = Field(default=None, max_length=64)
    batch_index: int | None = Field(default=None, ge=0, le=1000)
    batch_size: int | None = Field(default=None, ge=1, le=1000)
    langfuse_trace_id: str | None = None
    langfuse_trace_url: str | None = None
    created_at: datetime


class BenchmarkBucket(BaseModel):
    """Aggregated leaderboard metrics for one model or chunking strategy."""

    model_config = ConfigDict(extra="forbid")

    label: str
    trials: int
    wins: int
    ties: int
    losses: int
    avg_ttft_ms: float | None = None
    avg_total_ms: float = 0.0
    avg_faithfulness: float | None = None
    avg_relevancy: float | None = None
    total_cost_usd: float = 0.0


class ArenaModeCounts(BaseModel):
    """Total persisted Arena runs broken down by experiment mode."""

    model_config = ConfigDict(extra="forbid")

    model_comparison: int = 0
    strategy_comparison: int = 0
    ablation: int = 0


class ArenaBenchmarksResponse(BaseModel):
    """Server-side SQL aggregation payload returned by ``GET /api/v1/arena/benchmarks``."""

    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    total_runs: int
    judged_runs: int
    baseline_runs: int = 0
    prompted_runs: int = 0
    total_cost_usd: float
    mode_counts: ArenaModeCounts
    models: list[BenchmarkBucket]
    strategies: list[BenchmarkBucket]
