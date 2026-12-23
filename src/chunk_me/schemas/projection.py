"""Pydantic schemas for 2D PCA vector-space projections."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class VectorProjectionPoint(BaseModel):
    """Single projected chunk point inside a 2D PCA embedding map."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: UUID
    chunk_index: int = Field(ge=0)
    chunk_level: Literal["standard", "parent", "child"]
    x: float
    y: float
    page_number: int | None = None
    section_path: str | None = None
    token_count: int = Field(ge=0)
    snippet: str


class QueryProjectionPoint(BaseModel):
    """Optional search query projected into the same normalized 2D PCA space."""

    model_config = ConfigDict(extra="forbid")

    query: str
    x: float
    y: float


class VectorProjectionResponse(BaseModel):
    """Full response payload returned by the index vector-map projection endpoint."""

    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    index_id: UUID
    strategy: str
    total_embedded_chunks: int = Field(ge=0)
    projected_chunks: int = Field(ge=0)
    truncated: bool = False
    explained_variance_ratio: tuple[float, float]
    points: list[VectorProjectionPoint]
    query_point: QueryProjectionPoint | None = None
    query_warning: str | None = None
    cached: bool = False
