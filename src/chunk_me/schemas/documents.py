"""Pydantic schemas for document parsing results, summaries, and index job status."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from chunk_me.schemas.chunking import ChunkingConfig

IndexStatus = Literal["pending", "running", "ready", "failed"]
FigureSourceType = Literal["raster", "vector"]


class FigureDraft(BaseModel):
    """Offline-extracted PDF figure thumbnail and metadata ready for DB persistence."""

    model_config = ConfigDict(extra="forbid")

    figure_id: str = Field(min_length=1, max_length=32)
    page_number: int = Field(ge=1)
    source_type: FigureSourceType
    image_sha256: str = Field(min_length=64, max_length=64)
    media_type: str = Field(min_length=1, max_length=32)
    image_bytes: bytes
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    nearby_caption: str | None = None


class FigureSummary(BaseModel):
    """Public metadata snapshot for a persisted ``DocumentFigure``."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    figure_id: str
    page_number: int
    source_type: FigureSourceType
    image_sha256: str
    media_type: str
    width: int
    height: int
    nearby_caption: str | None = None
    vision_description: str | None = None
    vision_model: str | None = None
    created_at: datetime


class PageSpan(BaseModel):
    """Character offset interval mapping a PDF page inside ``Document.raw_text``."""

    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(ge=1)
    start_char: int = Field(ge=0)
    end_char: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_bounds(self) -> "PageSpan":
        """Ensure end_char >= start_char."""
        if self.end_char < self.start_char:
            raise ValueError("end_char must be greater than or equal to start_char")
        return self


class ParseResult(BaseModel):
    """Normalized output produced by ``DocumentParser``."""

    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(min_length=1, max_length=128)
    byte_size: int = Field(ge=1)
    sha256: str = Field(min_length=64, max_length=64)
    raw_text: str = Field(min_length=1)
    cleaned_raw_text: str | None = None
    page_map: list[PageSpan] = Field(default_factory=list)
    cleaned_page_map: list[PageSpan] | None = None
    page_count: int = Field(ge=1)
    header_footer_blocks_stripped: int = Field(default=0, ge=0)
    header_footer_samples: list[str] = Field(default_factory=list)
    figures: list[FigureDraft] = Field(default_factory=list)
    figure_count: int = Field(default=0, ge=0)


class IndexJobStatus(BaseModel):
    """Status and progress snapshot of a ``DocumentIndex`` job."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    config_hash: str
    name: str | None = None
    strategy: str
    config: ChunkingConfig
    status: IndexStatus
    total_chunks: int
    embedded_chunks: int
    error_message: str | None = None
    created_at: datetime


class DocumentSummary(BaseModel):
    """Summary metadata for a stored document and its indexed strategies."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    content_type: str
    byte_size: int
    sha256: str
    is_demo: bool
    session_id: str | None = None
    has_cleaned_text: bool = False
    figure_count: int = 0
    features: dict[str, object] | None = None
    profiler_thread_id: str | None = None
    custom_instructions: str | None = None
    created_at: datetime
    indexes: list[IndexJobStatus] = Field(default_factory=list)


def normalize_optional_strategy_name(value: str | None) -> str | None:
    """Strip whitespace and normalize blank strategy names to ``None``."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class UpdateIndexRequest(BaseModel):
    """Request body for renaming an existing ``DocumentIndex``."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=120)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        """Strip whitespace and normalize blank strategy names to ``None``."""
        return normalize_optional_strategy_name(value)


MAX_CUSTOM_INSTRUCTIONS_CHARS = 2000


def normalize_custom_instructions(value: str | None) -> str | None:
    """Strip outer whitespace and collapse blank custom instructions to ``None``."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class UpdateInstructionsRequest(BaseModel):
    """Request body for updating or clearing document-level custom instructions."""

    model_config = ConfigDict(extra="forbid")

    custom_instructions: str | None = Field(default=None, max_length=MAX_CUSTOM_INSTRUCTIONS_CHARS)

    @field_validator("custom_instructions")
    @classmethod
    def normalize_instructions(cls, value: str | None) -> str | None:
        """Strip outer whitespace and collapse blank instructions to ``None``."""
        return normalize_custom_instructions(value)
