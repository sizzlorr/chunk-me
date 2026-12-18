"""Pydantic v2 schemas for CLI RAG benchmark experiments, questions, run state, and analysis."""

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Literal
from uuid import NAMESPACE_DNS, UUID, uuid5

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    field_validator,
    model_validator,
)

from chunk_me.core.model_catalog import get_model_spec
from chunk_me.schemas.arena import ArenaMode, ArenaSide, ArenaStreamRequest, SidePipelineConfig
from chunk_me.schemas.chunking import ChunkingConfig
from chunk_me.schemas.query_generator import QuestionCategory
from chunk_me.schemas.results import (
    FailureBucketName,
    FailureTaxonomySummary,
    validate_report_slug,
)
from chunk_me.schemas.retrieval import RetrieveRequest

BATCH_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
QUESTION_ID_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")

QuestionSource = Literal["suggested", "targeted"]
BaselineSide = Literal["a", "b", "both"]


class ExperimentDocumentRef(BaseModel):
    """Reference to the target document (local file path and/or persisted document UUID)."""

    model_config = ConfigDict(extra="forbid")

    path: str | None = Field(default=None, min_length=1, max_length=512)
    document_id: UUID | None = None
    filename: str | None = Field(default=None, min_length=1, max_length=255)

    @field_validator("path", "filename")
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        """Strip whitespace and normalize blank optional strings to None."""
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def validate_target_present(self) -> "ExperimentDocumentRef":
        """Require at least one of ``path`` or ``document_id``."""
        if self.path is None and self.document_id is None:
            raise ValueError("document must specify at least one of 'path' or 'document_id'.")
        return self


class ExperimentSharedConfig(BaseModel):
    """Shared experiment defaults inherited by all A/B comparison batches."""

    model_config = ConfigDict(extra="forbid")

    slug: str = Field(min_length=3, max_length=80)
    title: str = Field(min_length=1, max_length=200)
    document: ExperimentDocumentRef
    indexes: dict[str, ChunkingConfig] = Field(min_length=1)
    baseline_index: str | None = Field(default=None, min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=128)
    judge_model: str | None = Field(default=None, max_length=128)
    run_eval: bool = True
    pipeline_defaults: SidePipelineConfig = Field(default_factory=SidePipelineConfig)

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str) -> str:
        """Validate report slug against M18 URL-safe slug rules."""
        return validate_report_slug(value)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        """Strip whitespace and reject blank experiment titles."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("title must not be blank.")
        return stripped

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: str) -> str:
        """Ensure shared default model belongs to ``MODEL_CATALOG``."""
        if get_model_spec(value) is None:
            raise ValueError(f"Unsupported shared model '{value}'.")
        return value

    @field_validator("judge_model")
    @classmethod
    def validate_judge_model(cls, value: str | None) -> str | None:
        """Ensure optional shared judge model belongs to ``MODEL_CATALOG``."""
        if value is not None and get_model_spec(value) is None:
            raise ValueError(f"Unsupported shared judge_model '{value}'.")
        return value

    @model_validator(mode="after")
    def validate_baseline_index(self) -> "ExperimentSharedConfig":
        """Verify ``baseline_index`` references a declared key in ``indexes``."""
        if self.baseline_index is not None and self.baseline_index not in self.indexes:
            raise ValueError(
                f"baseline_index '{self.baseline_index}' is not defined in shared.indexes."
            )
        return self


class BatchSideSpec(BaseModel):
    """Per-side overrides within one A/B benchmark batch."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=160)
    index: str | None = Field(default=None, min_length=1, max_length=64)
    model: str | None = Field(default=None, max_length=128)
    pipeline_overrides: dict[str, Any] = Field(default_factory=dict)
    is_baseline: bool = False

    @field_validator("label")
    @classmethod
    def validate_label(cls, value: str) -> str:
        """Strip whitespace and reject blank side labels."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("side label must not be blank.")
        return stripped

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: str | None) -> str | None:
        """Ensure optional side model belongs to ``MODEL_CATALOG``."""
        if value is not None and get_model_spec(value) is None:
            raise ValueError(f"Unsupported side model '{value}'.")
        return value


class ExperimentBatchConfig(BaseModel):
    """Named A/B comparison batch inheriting defaults from ``ExperimentSharedConfig``."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=200)
    mode: ArenaMode
    side_a: BatchSideSpec
    side_b: BatchSideSpec
    question_ids: list[str] | None = Field(default=None, min_length=1)
    judge_model: str | None = Field(default=None, max_length=128)
    run_eval: bool | None = None

    @field_validator("id")
    @classmethod
    def validate_batch_id(cls, value: str) -> str:
        """Validate batch identifier format for filesystem paths and state keys."""
        cleaned = value.strip()
        if not BATCH_ID_PATTERN.match(cleaned):
            raise ValueError(
                "batch id must be 1-64 lowercase alphanumeric characters, hyphens, or underscores."
            )
        return cleaned

    @field_validator("label")
    @classmethod
    def validate_label(cls, value: str) -> str:
        """Strip whitespace and reject blank batch labels."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("batch label must not be blank.")
        return stripped

    @field_validator("question_ids")
    @classmethod
    def validate_unique_question_ids(cls, value: list[str] | None) -> list[str] | None:
        """Reject duplicate question IDs inside one batch."""
        if value is None:
            return None
        seen: set[str] = set()
        for qid in value:
            if qid in seen:
                raise ValueError(f"Duplicate question_id '{qid}' in batch question_ids.")
            seen.add(qid)
        return value

    @field_validator("judge_model")
    @classmethod
    def validate_judge_model(cls, value: str | None) -> str | None:
        """Ensure optional batch judge model belongs to ``MODEL_CATALOG``."""
        if value is not None and get_model_spec(value) is None:
            raise ValueError(f"Unsupported batch judge_model '{value}'.")
        return value


class ResolvedBatchSpec(BaseModel):
    """Concrete batch settings resolved by merging ``side_a`` and ``side_b`` onto ``shared``."""

    model_config = ConfigDict(extra="forbid")

    batch_id: str
    batch_label: str
    mode: ArenaMode
    index_a_key: str
    index_b_key: str
    model_a: str
    model_b: str
    config_a: SidePipelineConfig
    config_b: SidePipelineConfig
    judge_model: str | None
    run_eval: bool
    side_a_label: str
    side_b_label: str
    baseline_side: BaselineSide
    question_ids: list[str] | None = None


def _placeholder_doc_uuid() -> UUID:
    return uuid5(NAMESPACE_DNS, "chunkme-bench-doc")


def _placeholder_index_uuid(index_key: str) -> UUID:
    return uuid5(NAMESPACE_DNS, f"chunkme-bench-index:{index_key}")


def _resolve_side_index_key(
    side: BatchSideSpec,
    shared: ExperimentSharedConfig,
    *,
    batch_id: str,
    side_name: str,
) -> str:
    if side.index is not None:
        if side.index not in shared.indexes:
            raise ValueError(
                f"Batch '{batch_id}' {side_name}.index '{side.index}' is not defined in "
                "shared.indexes."
            )
        return side.index
    if shared.baseline_index is not None:
        return shared.baseline_index
    if len(shared.indexes) == 1:
        return next(iter(shared.indexes))
    raise ValueError(
        f"Batch '{batch_id}' {side_name}.index must be specified when shared.indexes has "
        "multiple entries and shared.baseline_index is unset."
    )


def _merge_side_pipeline_config(
    defaults: SidePipelineConfig,
    overrides: dict[str, Any],
) -> SidePipelineConfig:
    if not overrides:
        return defaults.model_copy(deep=True)
    merged = {**defaults.model_dump(mode="python"), **overrides}
    return SidePipelineConfig.model_validate(merged)


def _is_side_baseline(
    side: BatchSideSpec,
    index_key: str,
    shared: ExperimentSharedConfig,
) -> bool:
    return (
        side.is_baseline
        or "baseline" in side.label.lower()
        or (shared.baseline_index is not None and index_key == shared.baseline_index)
        or index_key.lower() == "baseline"
    )


class ExperimentConfig(BaseModel):
    """Top-level ``configs.json`` schema for CLI RAG benchmark experiments."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    shared: ExperimentSharedConfig
    batches: list[ExperimentBatchConfig] = Field(min_length=1)

    def resolve_batch_spec(self, batch: ExperimentBatchConfig) -> ResolvedBatchSpec:
        """Resolve a batch configuration by inheriting ``shared`` defaults and side overrides."""
        index_a_key = _resolve_side_index_key(
            batch.side_a, self.shared, batch_id=batch.id, side_name="side_a"
        )
        if batch.mode in {"model_comparison", "ablation"} and batch.side_b.index is None:
            index_b_key = index_a_key
        else:
            index_b_key = _resolve_side_index_key(
                batch.side_b, self.shared, batch_id=batch.id, side_name="side_b"
            )
        if batch.mode == "model_comparison" and index_b_key != index_a_key:
            raise ValueError(
                f"Batch '{batch.id}' uses mode='model_comparison' so side_b.index "
                f"('{index_b_key}') must match side_a.index ('{index_a_key}')."
            )
        model_a = batch.side_a.model or self.shared.model
        model_b = batch.side_b.model or self.shared.model
        config_a = _merge_side_pipeline_config(
            self.shared.pipeline_defaults, batch.side_a.pipeline_overrides
        )
        config_b = _merge_side_pipeline_config(
            self.shared.pipeline_defaults, batch.side_b.pipeline_overrides
        )
        judge_model = (
            batch.judge_model if batch.judge_model is not None else self.shared.judge_model
        )
        run_eval = batch.run_eval if batch.run_eval is not None else self.shared.run_eval

        a_base = _is_side_baseline(batch.side_a, index_a_key, self.shared)
        b_base = _is_side_baseline(batch.side_b, index_b_key, self.shared)
        if not a_base and not b_base:
            raise ValueError(
                f"Batch '{batch.id}' violates Baseline-First: at least one side must have "
                "is_baseline=true, 'baseline' in its label, or reference the baseline index."
            )
        baseline_side: BaselineSide = "both" if (a_base and b_base) else ("a" if a_base else "b")

        return ResolvedBatchSpec(
            batch_id=batch.id,
            batch_label=batch.label,
            mode=batch.mode,
            index_a_key=index_a_key,
            index_b_key=index_b_key,
            model_a=model_a,
            model_b=model_b,
            config_a=config_a,
            config_b=config_b,
            judge_model=judge_model,
            run_eval=run_eval,
            side_a_label=batch.side_a.label,
            side_b_label=batch.side_b.label,
            baseline_side=baseline_side,
            question_ids=batch.question_ids,
        )

    def resolve_batch(self, batch_id: str) -> ResolvedBatchSpec:
        """Look up and resolve a batch by ``batch_id``."""
        for batch in self.batches:
            if batch.id == batch_id:
                return self.resolve_batch_spec(batch)
        raise KeyError(f"Unknown batch_id '{batch_id}'.")

    def resolve_all_batches(self) -> list[ResolvedBatchSpec]:
        """Resolve all configured batches in order."""
        return [self.resolve_batch_spec(batch) for batch in self.batches]

    def build_arena_request(
        self,
        resolved: ResolvedBatchSpec,
        *,
        document_id: UUID,
        index_ids_by_key: dict[str, UUID],
        question: "BenchmarkQuestion",
        batch_index: int | None = None,
        batch_size: int | None = None,
    ) -> ArenaStreamRequest:
        """Construct a validated ``ArenaStreamRequest`` for one batch question."""
        index_a_id = index_ids_by_key[resolved.index_a_key]
        index_b_id: UUID | None = (
            index_ids_by_key[resolved.index_b_key] if resolved.mode != "model_comparison" else None
        )
        return ArenaStreamRequest(
            document_id=document_id,
            mode=resolved.mode,
            query=question.question,
            index_a_id=index_a_id,
            index_b_id=index_b_id,
            model_a=resolved.model_a,
            model_b=resolved.model_b,
            top_k=resolved.config_a.top_k,
            use_reranker=resolved.config_a.use_reranker,
            rrf_k=resolved.config_a.rrf_k,
            temperature=resolved.config_a.temperature,
            judge_model=resolved.judge_model,
            run_eval=resolved.run_eval,
            expect_abstention=question.expect_abstention,
            config_a=resolved.config_a,
            config_b=resolved.config_b,
            batch_id=resolved.batch_id,
            batch_index=batch_index,
            batch_size=batch_size,
        )

    @model_validator(mode="after")
    def validate_batches_and_invariants(self) -> "ExperimentConfig":
        """Validate batch uniqueness, Baseline-First labeling, and ``ArenaStreamRequest`` rules."""
        seen_ids: set[str] = set()
        placeholder_doc = _placeholder_doc_uuid()
        placeholder_indexes = {key: _placeholder_index_uuid(key) for key in self.shared.indexes}
        probe_question = BenchmarkQuestion(
            id="validation-probe",
            question="Validation probe query for ArenaStreamRequest invariants.",
            category="fact_lookup",
            expect_abstention=False,
        )

        for batch in self.batches:
            if batch.id in seen_ids:
                raise ValueError(f"Duplicate batch id '{batch.id}' in configs.json.")
            seen_ids.add(batch.id)
            resolved = self.resolve_batch_spec(batch)
            try:
                self.build_arena_request(
                    resolved,
                    document_id=placeholder_doc,
                    index_ids_by_key=placeholder_indexes,
                    question=probe_question,
                )
            except ValueError as exc:
                raise ValueError(
                    f"Batch '{batch.id}' failed ArenaStreamRequest validation: {exc}"
                ) from exc
        return self

    def baseline_warnings(self) -> list[str]:
        """Return advisory warnings if a designated baseline index enables non-default flags."""
        baseline_keys: set[str] = set()
        if self.shared.baseline_index is not None:
            baseline_keys.add(self.shared.baseline_index)
        if "baseline" in self.shared.indexes:
            baseline_keys.add("baseline")
        for resolved in self.resolve_all_batches():
            if resolved.baseline_side in {"a", "both"}:
                baseline_keys.add(resolved.index_a_key)
            if resolved.baseline_side in {"b", "both"}:
                baseline_keys.add(resolved.index_b_key)

        warnings: list[str] = []
        for key in sorted(baseline_keys):
            cfg = self.shared.indexes[key]
            non_default_flags: list[str] = []
            if cfg.contextual_prefix:
                non_default_flags.append("contextual_prefix=True")
            if cfg.strip_headers_footers:
                non_default_flags.append("strip_headers_footers=True")
            if cfg.normalize_dot_leaders:
                non_default_flags.append("normalize_dot_leaders=True")
            if cfg.table_format != "markdown":
                non_default_flags.append(f"table_format={cfg.table_format!r}")
            if non_default_flags:
                warnings.append(
                    f"Baseline index '{key}' enables non-default ingestion flags "
                    f"({', '.join(non_default_flags)}). Verify this is intentional for a clean "
                    "Baseline-First control."
                )
        return warnings


class BenchmarkQuestion(BaseModel):
    """Single hybrid benchmark question entry in ``questions.json``."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64)
    question: str = Field(min_length=5, max_length=4000)
    category: QuestionCategory
    expect_abstention: bool = False
    rationale: str = Field(default="", max_length=500)
    source: QuestionSource = "targeted"
    expected_pages: list[int] = Field(default_factory=list)
    expected_facts: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def validate_question_id(cls, value: str) -> str:
        """Validate question ID format."""
        cleaned = value.strip()
        if not QUESTION_ID_PATTERN.match(cleaned):
            raise ValueError(
                "question id must be 1-64 characters of letters, digits, '.', '_', or '-'."
            )
        return cleaned

    @field_validator("question")
    @classmethod
    def validate_question_text(cls, value: str) -> str:
        """Strip whitespace and reject too-short question strings."""
        stripped = value.strip()
        if len(stripped) < 5:
            raise ValueError("question must contain at least 5 non-whitespace characters.")
        return stripped

    @field_validator("expected_pages")
    @classmethod
    def validate_expected_pages(cls, value: list[int]) -> list[int]:
        """Ensure all expected 1-indexed page numbers are >= 1 and deduplicated."""
        deduped: list[int] = []
        seen: set[int] = set()
        for page in value:
            if page < 1:
                raise ValueError(f"expected_pages entries must be >= 1 (got {page}).")
            if page not in seen:
                seen.add(page)
                deduped.append(page)
        return deduped

    @field_validator("expected_facts")
    @classmethod
    def validate_expected_facts(cls, value: list[str]) -> list[str]:
        """Strip whitespace and reject blank expected fact substrings."""
        cleaned: list[str] = []
        for item in value:
            stripped = item.strip()
            if not stripped:
                raise ValueError("expected_facts entries must not be blank.")
            cleaned.append(stripped)
        return cleaned

    @model_validator(mode="after")
    def validate_abstention_alignment(self) -> "BenchmarkQuestion":
        """Enforce ``expect_abstention=True`` on ``abstention_probe`` questions."""
        if self.category == "abstention_probe" and not self.expect_abstention:
            raise ValueError(
                f"Question '{self.id}' has category='abstention_probe' so "
                "expect_abstention must be true."
            )
        return self


_QuestionListAdapter: TypeAdapter[list[BenchmarkQuestion]] = TypeAdapter(list[BenchmarkQuestion])


class QuestionSet(BaseModel):
    """Validated collection of benchmark questions with uniqueness guarantees."""

    model_config = ConfigDict(extra="forbid")

    questions: list[BenchmarkQuestion] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_ids(self) -> "QuestionSet":
        """Ensure every question has a unique ``id``."""
        seen: set[str] = set()
        for item in self.questions:
            if item.id in seen:
                raise ValueError(f"Duplicate question id '{item.id}' in questions.json.")
            seen.add(item.id)
        return self

    def by_id(self) -> dict[str, BenchmarkQuestion]:
        """Return a mapping of ``question.id`` to ``BenchmarkQuestion``."""
        return {item.id: item for item in self.questions}

    def select_for_batch(self, resolved: ResolvedBatchSpec) -> list[BenchmarkQuestion]:
        """Return ordered questions targeted by ``resolved.question_ids`` (or all questions)."""
        if resolved.question_ids is None:
            return list(self.questions)
        lookup = self.by_id()
        return [lookup[qid] for qid in resolved.question_ids]


class CompletedQueryRecord(BaseModel):
    """Checkpoint record for one completed ``<batch_id>:<question_id>`` Arena query."""

    model_config = ConfigDict(extra="forbid")

    batch_id: str
    question_id: str
    run_id: UUID
    snapshot_path: str
    cost_usd: float = Field(ge=0.0)
    completed_at: str


class RunState(BaseModel):
    """Resumable per-experiment execution checkpoint stored in ``.state.json``."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    document_id: UUID | None = None
    document_filename: str | None = None
    document_sha256: str | None = None
    index_ids: dict[str, UUID] = Field(default_factory=dict)
    completed: dict[str, CompletedQueryRecord] = Field(default_factory=dict)
    total_spent_usd: float = Field(default=0.0, ge=0.0)
    halted_reason: str | None = None
    updated_at: str = ""

    @staticmethod
    def key_for(batch_id: str, question_id: str) -> str:
        """Build canonical checkpoint dictionary key for ``(batch_id, question_id)``."""
        return f"{batch_id}:{question_id}"


class BatchDryRunEstimate(BaseModel):
    """Estimated query count, USD spend range, and wall-clock range for one batch."""

    model_config = ConfigDict(extra="forbid")

    batch_id: str
    batch_label: str
    mode: ArenaMode
    query_count: int = Field(ge=0)
    estimated_cost_usd_low: float = Field(ge=0.0)
    estimated_cost_usd_high: float = Field(ge=0.0)
    estimated_seconds_low: float = Field(ge=0.0)
    estimated_seconds_high: float = Field(ge=0.0)


class DryRunEstimate(BaseModel):
    """Full offline dry-run plan for an experiment (indexes, queries, cost, time)."""

    model_config = ConfigDict(extra="forbid")

    slug: str
    title: str
    required_indexes: list[str]
    total_queries: int = Field(ge=0)
    answerable_queries: int = Field(ge=0)
    abstention_queries: int = Field(ge=0)
    estimated_cost_usd_low: float = Field(ge=0.0)
    estimated_cost_usd_high: float = Field(ge=0.0)
    estimated_seconds_low: float = Field(ge=0.0)
    estimated_seconds_high: float = Field(ge=0.0)
    baseline_warnings: list[str] = Field(default_factory=list)
    batches: list[BatchDryRunEstimate]


class StageLatencyStats(BaseModel):
    """Sample count, p50, and p95 latency in milliseconds for one pipeline stage."""

    model_config = ConfigDict(extra="forbid")

    count: int = Field(ge=0)
    p50_ms: float | None = None
    p95_ms: float | None = None


class SideLatencySummary(BaseModel):
    """Per-stage p50/p95 latency metrics for one Arena side."""

    model_config = ConfigDict(extra="forbid")

    embed_ms: StageLatencyStats
    db_search_ms: StageLatencyStats
    rerank_ms: StageLatencyStats
    ttft_ms: StageLatencyStats
    total_ms: StageLatencyStats


class AnswerableSummary(BaseModel):
    """Rolled-up quality and retrieval ground-truth metrics for non-abstention queries."""

    model_config = ConfigDict(extra="forbid")

    query_count: int = Field(ge=0)
    judged_count: int = Field(ge=0)
    wins_a: int = Field(ge=0)
    wins_b: int = Field(ge=0)
    ties: int = Field(ge=0)
    avg_faithfulness_a: float | None = None
    avg_faithfulness_b: float | None = None
    avg_relevancy_a: float | None = None
    avg_relevancy_b: float | None = None
    avg_citation_accuracy_a: float | None = None
    avg_citation_accuracy_b: float | None = None
    invalid_citations_a: int = Field(default=0, ge=0)
    invalid_citations_b: int = Field(default=0, ge=0)
    false_abstentions_a: int = Field(default=0, ge=0)
    false_abstentions_b: int = Field(default=0, ge=0)
    ground_truth_query_count: int = Field(default=0, ge=0)
    hit_at_k_a: float | None = None
    hit_at_k_b: float | None = None
    recall_at_k_a: float | None = None
    recall_at_k_b: float | None = None


class AbstentionSummary(BaseModel):
    """Rolled-up pass rate and faithfulness metrics for abstention-probe queries."""

    model_config = ConfigDict(extra="forbid")

    query_count: int = Field(ge=0)
    judged_count: int = Field(ge=0)
    passed_a: int = Field(ge=0)
    passed_b: int = Field(ge=0)
    pass_rate_a: float | None = None
    pass_rate_b: float | None = None
    avg_faithfulness_a: float | None = None
    avg_faithfulness_b: float | None = None


class FailureChunkRef(BaseModel):
    """Compact chunk rank/location trace for distilled failure-slice inspection."""

    model_config = ConfigDict(extra="forbid")

    chunk_index: int
    page_number: int | None = None
    section_path: str | None = None
    raw_rank: int
    final_rank: int
    rrf_score: float
    rerank_score: float | None = None


class FailureClassification(BaseModel):
    """Distilled root-cause classification for one failing or losing Arena side."""

    model_config = ConfigDict(extra="forbid")

    batch_id: str
    question_id: str
    run_id: str
    side: ArenaSide
    side_label: str
    category: str | None = None
    expect_abstention: bool
    bucket: FailureBucketName | None = None
    lost_comparison: bool = False
    query: str
    faithfulness: float | None = None
    answer_relevancy: float | None = None
    abstained: bool | None = None
    invalid_citations: list[int] = Field(default_factory=list)
    judge_notes: str = ""
    delivered_chunks: list[FailureChunkRef] = Field(default_factory=list)
    near_miss_chunks: list[FailureChunkRef] = Field(default_factory=list)


class BatchAnalysisSummary(BaseModel):
    """Distilled batch-level quality, latency, spend, and failure-taxonomy rollup."""

    model_config = ConfigDict(extra="forbid")

    batch_id: str
    batch_label: str
    mode: ArenaMode
    side_a_label: str
    side_b_label: str
    baseline_side: BaselineSide
    total_runs: int = Field(ge=0)
    total_cost_usd: float = Field(ge=0.0)
    answerable: AnswerableSummary
    abstention: AbstentionSummary
    latency_a: SideLatencySummary
    latency_b: SideLatencySummary
    failure_taxonomy: FailureTaxonomySummary


class AnalysisSummary(BaseModel):
    """Compact experiment-level summary persisted to ``runs/analysis_summary.json``."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    slug: str
    title: str
    total_runs: int = Field(ge=0)
    total_cost_usd: float = Field(ge=0.0)
    failure_taxonomy: FailureTaxonomySummary
    batches: list[BatchAnalysisSummary]
    top_failure_slices: list[FailureClassification] = Field(default_factory=list)


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically write UTF-8 text via a sibling temporary file and ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def atomic_write_model(path: Path, model: BaseModel) -> None:
    """Atomically serialize a Pydantic model as formatted JSON."""
    atomic_write_text(path, model.model_dump_json(indent=2) + "\n")


def build_retrieve_request(
    pipeline_cfg: SidePipelineConfig,
    *,
    query: str,
    index_id: UUID,
    top_k_override: int | None = None,
) -> RetrieveRequest:
    """Build a ``RetrieveRequest`` from ``SidePipelineConfig`` without manual field drift."""
    shared_fields = set(RetrieveRequest.model_fields) - {"query", "index_id", "top_k"}
    kwargs = pipeline_cfg.model_dump(mode="python", include=shared_fields)
    return RetrieveRequest(
        query=query,
        index_id=index_id,
        top_k=top_k_override if top_k_override is not None else pipeline_cfg.top_k,
        **kwargs,
    )


def load_experiment_config(path: Path) -> ExperimentConfig:
    """Load and strictly validate ``configs.json``."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return ExperimentConfig.model_validate(raw)


def load_question_set(path: Path) -> QuestionSet:
    """Load ``questions.json`` accepting either a JSON array or ``{"questions": [...]}``."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        questions = _QuestionListAdapter.validate_python(raw)
        return QuestionSet(questions=questions)
    if isinstance(raw, dict):
        return QuestionSet.model_validate(raw)
    raise ValueError("questions.json must contain a JSON array or an object with 'questions'.")


def save_question_set(path: Path, questions: list[BenchmarkQuestion]) -> None:
    """Write validated questions as a canonical formatted JSON array."""
    validated = QuestionSet(questions=questions)
    serialized = [item.model_dump(mode="json") for item in validated.questions]
    atomic_write_text(path, json.dumps(serialized, indent=2, ensure_ascii=False) + "\n")


def validate_experiment_cross_refs(
    config: ExperimentConfig,
    question_set: QuestionSet,
) -> None:
    """Validate that every batch's optional ``question_ids`` references existing questions."""
    known_ids = question_set.by_id()
    for batch in config.batches:
        if batch.question_ids is None:
            continue
        missing = [qid for qid in batch.question_ids if qid not in known_ids]
        if missing:
            raise ValueError(
                f"Batch '{batch.id}' references unknown question_ids: {', '.join(missing)}"
            )
