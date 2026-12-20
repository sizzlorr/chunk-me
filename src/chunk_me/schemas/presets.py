"""Pydantic v2 schemas for document-agnostic chunking and pipeline config presets."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from chunk_me.schemas.arena import SidePipelineConfig
from chunk_me.schemas.chunking import ChunkingConfig, ChunkingConfigAdapter

PresetKind = Literal["chunking", "pipeline"]

PIPELINE_CONFIG_ADAPTER: TypeAdapter[SidePipelineConfig] = TypeAdapter(SidePipelineConfig)


def validate_preset_config(
    kind: PresetKind,
    config: object,
) -> ChunkingConfig | SidePipelineConfig:
    """Validate that ``config`` strictly matches the declared preset ``kind``."""
    raw = config.model_dump(mode="python") if isinstance(config, BaseModel) else config
    if kind == "chunking":
        return ChunkingConfigAdapter.validate_python(raw)
    return PIPELINE_CONFIG_ADAPTER.validate_python(raw)


class _BasePresetCreate(BaseModel):
    """Shared fields for creating a reusable configuration preset."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    is_public: bool = False

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        """Strip whitespace and reject blank preset names."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("name must not be blank")
        return stripped

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str) -> str:
        """Strip surrounding whitespace from preset description."""
        return value.strip()


class ChunkingPresetCreate(_BasePresetCreate):
    """Request payload for creating a ``chunking`` preset."""

    kind: Literal["chunking"] = "chunking"
    config: ChunkingConfig


class PipelinePresetCreate(_BasePresetCreate):
    """Request payload for creating a ``pipeline`` preset."""

    kind: Literal["pipeline"] = "pipeline"
    config: SidePipelineConfig


ConfigPresetCreate = Annotated[
    ChunkingPresetCreate | PipelinePresetCreate,
    Field(discriminator="kind"),
]


class ConfigPresetUpdate(BaseModel):
    """Request body for ``PATCH /api/v1/presets/{preset_id}``."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    is_public: bool | None = None
    config: dict[str, object] | ChunkingConfig | SidePipelineConfig | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        """Strip whitespace and reject blank names when provided."""
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("name must not be blank")
        return stripped

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        """Strip surrounding whitespace when provided."""
        if value is None:
            return None
        return value.strip()


class _BasePresetRead(BaseModel):
    """Shared fields returned for any persisted ``ConfigPreset``."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    name: str
    description: str
    is_public: bool
    is_owner: bool = False
    created_at: datetime
    updated_at: datetime


class ChunkingPresetRead(_BasePresetRead):
    """Serialized ``chunking`` configuration preset."""

    kind: Literal["chunking"] = "chunking"
    config: ChunkingConfig


class PipelinePresetRead(_BasePresetRead):
    """Serialized ``pipeline`` configuration preset."""

    kind: Literal["pipeline"] = "pipeline"
    config: SidePipelineConfig


ConfigPresetRead = Annotated[
    ChunkingPresetRead | PipelinePresetRead,
    Field(discriminator="kind"),
]
