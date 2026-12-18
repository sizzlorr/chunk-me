"""Pydantic v2 schemas for programmatic citation checks and live LLM-as-a-Judge evals."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EvalRubric = Literal["standard", "no_citations", "abstention"]


class CitationCheckResult(BaseModel):
    """Deterministic audit of inline numeric citations ``[n]`` against retrieved chunks."""

    model_config = ConfigDict(extra="forbid")

    cited_indices: list[int] = Field(default_factory=list)
    valid_indices: list[int] = Field(default_factory=list)
    invalid_indices: list[int] = Field(default_factory=list)
    total_citations: int = Field(default=0, ge=0)
    has_citations: bool = False
    syntax_accuracy: float = Field(default=1.0, ge=0.0, le=1.0)


class SideEvalScore(BaseModel):
    """Per-side quality and citation faithfulness breakdown."""

    model_config = ConfigDict(extra="forbid")

    faithfulness: float = Field(ge=0.0, le=1.0)
    answer_relevancy: float = Field(ge=0.0, le=1.0)
    citation_accuracy: float = Field(ge=0.0, le=1.0)
    notes: str = Field(default="")
    citation_check: CitationCheckResult
    abstained: bool | None = None


class ArenaEvalResult(BaseModel):
    """Live evaluation verdict emitted over SSE and persisted on ``ArenaRun.eval_result``."""

    model_config = ConfigDict(extra="forbid")

    side_a: SideEvalScore
    side_b: SideEvalScore
    winner: Literal["a", "b", "tie"]
    reasoning: str = Field(min_length=1)
    judge_model: str
    eval_ms: float = Field(ge=0.0)
    used_fallback: bool = False
    fallback_reason: str | None = None
    rubric: EvalRubric = "standard"
