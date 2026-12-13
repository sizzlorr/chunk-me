"""Pydantic v2 schemas for on-demand synthetic question generation."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

QuestionCategory = Literal[
    "fact_lookup",
    "multi_chunk_synthesis",
    "tail_retrieval",
    "comparison",
    "abstention_probe",
]


class SuggestedQuestion(BaseModel):
    """Single categorized synthetic test question generated for a document."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=5, max_length=500)
    category: QuestionCategory
    rationale: str = Field(default="", max_length=240)


class SuggestQuestionsRequest(BaseModel):
    """Optional request body for ``POST /api/v1/documents/{document_id}/suggest-questions``."""

    model_config = ConfigDict(extra="forbid")

    force_refresh: bool = False


class SuggestQuestionsResponse(BaseModel):
    """Response payload containing stratified synthetic Arena test queries."""

    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    questions: list[SuggestedQuestion]
    model: str
    cached: bool = False
