"""Pydantic schemas for structural analysis, LangGraph Profiler HITL, and uploads."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from chunk_me.schemas.chunking import ChunkingConfig
from chunk_me.schemas.documents import DocumentSummary, normalize_optional_strategy_name

ConfidenceTier = Literal["high", "medium", "low"]


class DocumentFeatures(BaseModel):
    """Lightweight structural profile extracted without sending full text to an LLM."""

    model_config = ConfigDict(extra="forbid")

    char_count: int = Field(ge=0)
    word_count: int = Field(ge=0)
    token_count: int = Field(ge=0)
    page_count: int = Field(ge=1)
    paragraph_count: int = Field(ge=0)
    avg_paragraph_tokens: float = Field(ge=0.0)
    header_count: int = Field(ge=0)
    header_density_per_1k_tokens: float = Field(ge=0.0)
    max_header_depth: int = Field(ge=0, le=6)
    code_block_count: int = Field(ge=0)
    code_ratio: float = Field(ge=0.0, le=1.0)
    table_line_count: int = Field(ge=0)
    table_ratio: float = Field(ge=0.0, le=1.0)
    list_item_count: int = Field(ge=0)
    bold_subheading_count: int = Field(default=0, ge=0)
    max_section_tokens: int = Field(default=0, ge=0)
    detected_format: Literal["pdf", "markdown", "text"]
    max_code_block_tokens: int = Field(default=0, ge=0)
    paragraph_token_p95: float = Field(default=0.0, ge=0.0)
    late_code_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    has_mixed_code_and_prose: bool = False
    header_footer_blocks_stripped: int = Field(default=0, ge=0)
    header_footer_samples: list[str] = Field(default_factory=list)
    dot_leader_line_count: int = Field(default=0, ge=0)
    dot_leader_char_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    figure_count: int = Field(default=0, ge=0)
    figure_samples: list[str] = Field(default_factory=list)
    sample_zones: list[str] = Field(default_factory=list)
    sample_excerpts: list[str] = Field(default_factory=list)


class ProfilerRecommendation(BaseModel):
    """Chunking strategy recommendation returned by the Profiler Agent."""

    model_config = ConfigDict(extra="forbid")

    recommended_config: ChunkingConfig
    reasoning: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    confidence_tier: ConfidenceTier = "medium"
    calibration_factors: list[str] = Field(default_factory=list)
    risk_warnings: list[str] = Field(default_factory=list)
    alternative_config: ChunkingConfig | None = None
    used_fallback: bool = False


class ApproveIndexRequest(BaseModel):
    """Human-in-the-loop approval payload resuming a paused Profiler graph."""

    model_config = ConfigDict(extra="forbid")

    config: ChunkingConfig
    name: str | None = Field(default=None, max_length=120)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        """Strip whitespace and normalize blank strategy names to ``None``."""
        return normalize_optional_strategy_name(value)


class CreateIndexRequest(BaseModel):
    """Manual indexing payload adding an additional strategy to an existing document."""

    model_config = ConfigDict(extra="forbid")

    config: ChunkingConfig
    name: str | None = Field(default=None, max_length=120)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        """Strip whitespace and normalize blank strategy names to ``None``."""
        return normalize_optional_strategy_name(value)


class UploadDocumentResponse(BaseModel):
    """Response returned by ``POST /api/v1/documents/upload`` at the HITL pause."""

    model_config = ConfigDict(extra="forbid")

    document: DocumentSummary
    features: DocumentFeatures
    recommendation: ProfilerRecommendation
    thread_id: str


class ProfilerStateResponse(BaseModel):
    """Hydrated pending HITL Profiler state for an unapproved uploaded document."""

    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    thread_id: str
    features: DocumentFeatures
    recommendation: ProfilerRecommendation
