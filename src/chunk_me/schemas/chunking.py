"""Polymorphic Pydantic v2 chunking configurations and canonical config hashing."""

import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

_VALID_ATX_HEADERS = frozenset({"#", "##", "###", "####", "#####", "######"})
EmbeddingProviderName = Literal["gemini", "openrouter"]


class RecursiveConfig(BaseModel):
    """Token-bounded recursive character splitting configuration."""

    model_config = ConfigDict(extra="forbid")

    strategy: Literal["recursive"] = "recursive"
    chunk_size: int = Field(default=512, ge=32, le=8192)
    chunk_overlap: int = Field(default=64, ge=0, le=4096)
    separators: list[str] = Field(default_factory=lambda: ["\n\n", "\n", ". ", " ", ""])
    contextual_prefix: bool = False
    embedding_provider: EmbeddingProviderName = "gemini"

    @field_validator("separators")
    @classmethod
    def validate_separators_non_empty(cls, value: list[str]) -> list[str]:
        """Require at least one separator (typically ending with empty string fallback)."""
        if not value:
            raise ValueError("separators must contain at least one entry")
        return value

    @model_validator(mode="after")
    def validate_overlap_lt_size(self) -> "RecursiveConfig":
        """Ensure overlap is strictly smaller than chunk_size so splitting makes progress."""
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("chunk_overlap must be strictly less than chunk_size")
        return self


class ParentChildConfig(BaseModel):
    """Two-tier hierarchical splitting: child chunks indexed, parent chunks hydrated."""

    model_config = ConfigDict(extra="forbid")

    strategy: Literal["parent_child"] = "parent_child"
    parent_chunk_size: int = Field(default=1200, ge=64, le=16384)
    parent_overlap: int = Field(default=0, ge=0, le=4096)
    child_chunk_size: int = Field(default=256, ge=32, le=4096)
    child_overlap: int = Field(default=32, ge=0, le=2048)
    contextual_prefix: bool = False
    embedding_provider: EmbeddingProviderName = "gemini"

    @model_validator(mode="after")
    def validate_hierarchy(self) -> "ParentChildConfig":
        """Enforce parent_overlap < parent_chunk_size and child_overlap < child_chunk_size."""
        if self.parent_overlap >= self.parent_chunk_size:
            raise ValueError("parent_overlap must be strictly less than parent_chunk_size")
        if self.child_overlap >= self.child_chunk_size:
            raise ValueError("child_overlap must be strictly less than child_chunk_size")
        if self.child_chunk_size >= self.parent_chunk_size:
            raise ValueError("child_chunk_size must be strictly less than parent_chunk_size")
        return self


class SemanticConfig(BaseModel):
    """Embedding-similarity breakpoint splitting configuration."""

    model_config = ConfigDict(extra="forbid")

    strategy: Literal["semantic"] = "semantic"
    breakpoint_threshold: float = Field(default=0.75, ge=0.1, le=0.99)
    min_chunk_size: int = Field(default=128, ge=16, le=4096)
    max_chunk_size: int | None = Field(default=None, ge=64, le=8192)
    contextual_prefix: bool = False
    embedding_provider: EmbeddingProviderName = "gemini"

    @model_validator(mode="after")
    def validate_size_bounds(self) -> "SemanticConfig":
        """Ensure min_chunk_size does not exceed optional max_chunk_size."""
        if self.max_chunk_size is not None and self.min_chunk_size > self.max_chunk_size:
            raise ValueError("min_chunk_size must be less than or equal to max_chunk_size")
        return self


class MarkdownConfig(BaseModel):
    """Markdown ATX-header-aware hierarchical splitting configuration."""

    model_config = ConfigDict(extra="forbid")

    strategy: Literal["markdown"] = "markdown"
    headers_to_split_on: list[str] = Field(default_factory=lambda: ["#", "##", "###"])
    max_chunk_size: int = Field(default=800, ge=64, le=8192)
    strip_headers: bool = False
    contextual_prefix: bool = False
    embedding_provider: EmbeddingProviderName = "gemini"

    @field_validator("headers_to_split_on")
    @classmethod
    def validate_headers(cls, value: list[str]) -> list[str]:
        """Accept valid ATX header prefixes (# through ######) and deduplicate."""
        if not value:
            raise ValueError("headers_to_split_on must contain at least one header prefix")
        deduped: list[str] = []
        seen: set[str] = set()
        for raw in value:
            header = raw.strip()
            if header not in _VALID_ATX_HEADERS:
                raise ValueError(
                    f"Invalid ATX header prefix {raw!r}; expected one of '#' through '######'"
                )
            if header not in seen:
                seen.add(header)
                deduped.append(header)
        return deduped


ChunkingConfig = Annotated[
    RecursiveConfig | ParentChildConfig | SemanticConfig | MarkdownConfig,
    Field(discriminator="strategy"),
]

ChunkingConfigAdapter: TypeAdapter[ChunkingConfig] = TypeAdapter(ChunkingConfig)


def compute_config_hash(config: ChunkingConfig) -> str:
    """Return a deterministic SHA-256 hex digest for any ``ChunkingConfig`` variant."""
    payload = config.model_dump(mode="json")
    # Omit default "gemini" so existing pre-M8+ indexes keep identical canonical hashes.
    if payload.get("embedding_provider") == "gemini":
        payload.pop("embedding_provider", None)
    canonical_json = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
