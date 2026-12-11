"""Pydantic schemas for the Dual-Mode Arena, model catalog, and run history."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from chunk_me.schemas.evals import ArenaEvalResult
from chunk_me.schemas.retrieval import RetrievalTelemetry, RetrievedChunk
from chunk_me.services.llm.catalog import get_model_spec

ArenaMode = Literal["model_comparison", "strategy_comparison"]
ArenaSide = Literal["a", "b"]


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
    top_k: int = Field(default=5, ge=1, le=20)
    use_reranker: bool = True
    rrf_k: int = Field(default=60, ge=1, le=1000)
    temperature: float = Field(default=0.2, ge=0.0, le=1.5)
    judge_model: str | None = Field(default=None, max_length=128)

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
        else:
            if self.index_b_id is None:
                raise ValueError("strategy_comparison requires index_b_id.")
            if self.index_b_id == self.index_a_id:
                raise ValueError("strategy_comparison requires two distinct index IDs.")
            if self.model_b is None:
                self.model_b = self.model_a
            elif get_model_spec(self.model_b) is None:
                raise ValueError(f"Unsupported model_b '{self.model_b}'.")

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


class RetrievalSnapshot(BaseModel):
    """Persisted retrieval chunks and telemetry emitted over SSE and stored on ``ArenaRun``."""

    model_config = ConfigDict(extra="forbid")

    chunks: list[RetrievedChunk]
    telemetry: RetrievalTelemetry


class ArenaRetrySideRequest(BaseModel):
    """Request payload submitted to ``POST /api/v1/arena/runs/{run_id}/retry-side``."""

    model_config = ConfigDict(extra="forbid")

    side: ArenaSide
    model: str | None = Field(default=None, max_length=128)
    temperature: float = Field(default=0.2, ge=0.0, le=1.5)
    judge_model: str | None = Field(default=None, max_length=128)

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
    langfuse_trace_id: str | None = None
    created_at: datetime
