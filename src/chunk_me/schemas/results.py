"""Pydantic v2 schemas for persisted RAG benchmark reports and failure taxonomy."""

import json
import re
import urllib.parse
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from chunk_me.schemas.arena import (
    ArenaMode,
    RetrievalSnapshot,
    SideMetrics,
    SidePipelineConfig,
)
from chunk_me.schemas.evals import ArenaEvalResult

SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{2,79}$")
RESERVED_SLUGS: frozenset[str] = frozenset({"new", "data", "api", "assets", "edit", "compare"})
MAX_REPORT_PAYLOAD_BYTES = 10 * 1024 * 1024
MAX_EXPERIMENT_META_BYTES = 1 * 1024 * 1024

FailureBucketName = Literal[
    "reranker_demotion",
    "cutoff_miss",
    "retrieval_or_chunking_miss",
    "synthesis_or_citation_error",
    "abstention_error",
]


def validate_report_slug(value: str) -> str:
    """Validate a report slug against ``SLUG_PATTERN`` and reserved path segments."""
    cleaned = value.strip()
    if not SLUG_PATTERN.match(cleaned):
        raise ValueError(
            "slug must be 3-80 characters of lowercase letters, digits, and hyphens, "
            "starting with an alphanumeric character."
        )
    if cleaned in RESERVED_SLUGS:
        raise ValueError(f"slug '{cleaned}' is reserved and cannot be used.")
    return cleaned


def _json_byte_size(value: object) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


class FailureTaxonomyCounts(BaseModel):
    """Per-bucket failure counts across the 5 deterministic RAG failure modes."""

    model_config = ConfigDict(extra="forbid")

    reranker_demotion: int = Field(default=0, ge=0)
    cutoff_miss: int = Field(default=0, ge=0)
    retrieval_or_chunking_miss: int = Field(default=0, ge=0)
    synthesis_or_citation_error: int = Field(default=0, ge=0)
    abstention_error: int = Field(default=0, ge=0)
    total_failures: int = Field(default=0, ge=0)


class FailureTaxonomySummary(BaseModel):
    """Failure taxonomy broken down by Side A, Side B, and combined totals."""

    model_config = ConfigDict(extra="forbid")

    side_a: FailureTaxonomyCounts
    side_b: FailureTaxonomyCounts
    combined: FailureTaxonomyCounts


class BenchmarkReportRunEntry(BaseModel):
    """Self-contained Arena run snapshot stored inside ``BenchmarkReportPayload``."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    document_id: str | None = Field(default=None, max_length=128)
    mode: ArenaMode = "strategy_comparison"
    query: str = Field(min_length=1, max_length=4000)
    suite_key: str | None = Field(default=None, max_length=160)
    suite_label: str | None = Field(default=None, max_length=200)
    batch_id: str | None = Field(default=None, max_length=64)
    batch_index: int | None = Field(default=None, ge=0, le=1000)
    batch_size: int | None = Field(default=None, ge=1, le=1000)
    index_a_id: str | None = Field(default=None, max_length=128)
    index_b_id: str | None = Field(default=None, max_length=128)
    model_a: str = Field(min_length=1, max_length=128)
    model_b: str = Field(min_length=1, max_length=128)
    retrieval_a: RetrievalSnapshot | None = None
    retrieval_b: RetrievalSnapshot | None = None
    response_a: str = ""
    response_b: str = ""
    metrics_a: SideMetrics
    metrics_b: SideMetrics
    eval_result: ArenaEvalResult | None = None
    config_a: SidePipelineConfig | None = None
    config_b: SidePipelineConfig | None = None
    langfuse_trace_id: str | None = Field(default=None, max_length=128)
    langfuse_trace_url: str | None = Field(default=None, max_length=512)

    @field_validator("langfuse_trace_url")
    @classmethod
    def validate_langfuse_trace_url(cls, value: str | None) -> str | None:
        """Allow only HTTP(S) URLs for ``langfuse_trace_url``."""
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            return None
        parsed = urllib.parse.urlparse(stripped)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError("langfuse_trace_url must be a valid http:// or https:// URL.")
        return stripped

    created_at: str | None = Field(default=None, max_length=64)
    category: str | None = Field(default=None, max_length=64)
    expect_abstention: bool = False
    expected_pages: list[int] = Field(default_factory=list)
    expected_facts: list[str] = Field(default_factory=list)


class BenchmarkReportPayload(BaseModel):
    """Canonical version-1 persisted benchmark payload."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    side_a_label: str | None = Field(default=None, max_length=160)
    side_b_label: str | None = Field(default=None, max_length=160)
    runs: list[BenchmarkReportRunEntry] = Field(min_length=1, max_length=500)


class BenchmarkReportRunTag(BaseModel):
    """Optional query metadata attached when building a report from ``arena_run_ids``."""

    model_config = ConfigDict(extra="forbid")

    run_id: UUID
    category: str | None = Field(default=None, max_length=64)
    expect_abstention: bool = False
    expected_pages: list[int] = Field(default_factory=list)
    expected_facts: list[str] = Field(default_factory=list)
    suite_key: str | None = Field(default=None, max_length=160)
    suite_label: str | None = Field(default=None, max_length=200)


class BenchmarkReportCreate(BaseModel):
    """Request body for ``POST /api/v1/results``."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    slug: str | None = Field(default=None, min_length=3, max_length=80)
    document_filename: str | None = Field(default=None, max_length=255)
    is_public: bool = False
    conclusions_md: str = Field(default="", max_length=200_000)
    experiment_meta: dict[str, Any] = Field(default_factory=dict)
    side_a_label: str | None = Field(default=None, max_length=160)
    side_b_label: str | None = Field(default=None, max_length=160)
    arena_run_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=500)
    run_tags: list[BenchmarkReportRunTag] = Field(default_factory=list)
    payload: BenchmarkReportPayload | None = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        """Strip surrounding whitespace and reject blank titles."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("title must not be blank")
        return stripped

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str | None) -> str | None:
        """Validate explicit slug format and reserved words."""
        if value is None:
            return None
        return validate_report_slug(value)

    @field_validator("document_filename")
    @classmethod
    def validate_document_filename(cls, value: str | None) -> str | None:
        """Normalize optional document_filename."""
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def validate_source_and_bounds(self) -> "BenchmarkReportCreate":
        """Enforce exactly one snapshot source and payload/metadata byte limits."""
        has_ids = self.arena_run_ids is not None
        has_payload = self.payload is not None
        if has_ids == has_payload:
            raise ValueError("Provide exactly one of 'arena_run_ids' or 'payload'.")

        if _json_byte_size(self.experiment_meta) > MAX_EXPERIMENT_META_BYTES:
            raise ValueError("experiment_meta exceeds the 1 MiB size limit.")

        if self.payload is not None:
            meta_filename = self.experiment_meta.get("document_filename")
            resolved_filename = self.document_filename or (
                meta_filename.strip() if isinstance(meta_filename, str) else ""
            )
            if not resolved_filename:
                raise ValueError("document_filename is required when supplying payload directly.")
            self.document_filename = resolved_filename[:255]
            if _json_byte_size(self.payload.model_dump(mode="json")) > MAX_REPORT_PAYLOAD_BYTES:
                raise ValueError("payload exceeds the 10 MiB size limit.")

        return self


class BenchmarkReportUpdate(BaseModel):
    """Request body for ``PATCH /api/v1/results/{id_or_slug}``."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    slug: str | None = Field(default=None, min_length=3, max_length=80)
    is_public: bool | None = None
    conclusions_md: str | None = Field(default=None, max_length=200_000)
    experiment_meta: dict[str, Any] | None = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str | None) -> str | None:
        """Strip surrounding whitespace and reject blank titles when provided."""
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("title must not be blank")
        return stripped

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str | None) -> str | None:
        """Validate explicit slug format and reserved words when provided."""
        if value is None:
            return None
        return validate_report_slug(value)

    @model_validator(mode="after")
    def validate_meta_bounds(self) -> "BenchmarkReportUpdate":
        """Enforce 1 MiB size limit on updated ``experiment_meta``."""
        if (
            self.experiment_meta is not None
            and _json_byte_size(self.experiment_meta) > MAX_EXPERIMENT_META_BYTES
        ):
            raise ValueError("experiment_meta exceeds the 1 MiB size limit.")
        return self


class BenchmarkReportSummary(BaseModel):
    """Summary metadata returned by ``GET /api/v1/results``."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    slug: str | None = None
    is_public: bool
    is_owner: bool = False
    title: str
    document_filename: str
    experiment_meta: dict[str, Any]
    run_count: int = Field(ge=0)
    total_cost_usd: float = Field(ge=0.0)
    failure_taxonomy: FailureTaxonomySummary
    created_at: datetime
    updated_at: datetime


class BenchmarkReportDetail(BenchmarkReportSummary):
    """Full persisted report returned by ``GET /api/v1/results/{id_or_slug}``."""

    payload: BenchmarkReportPayload
    conclusions_md: str


class ProdPublishConfigResponse(BaseModel):
    """Local-dev capability flag indicating whether ``Publish to Prod`` is enabled."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    target_base_url: str | None = None
    has_default_passcode: bool = False


class PublishToProdRequest(BaseModel):
    """Request body for local-dev ``POST /api/v1/results/{id_or_slug}/publish-to-prod``."""

    model_config = ConfigDict(extra="forbid")

    passcode: SecretStr | None = None
    slug: str | None = Field(default=None, min_length=3, max_length=80)
    is_public: bool = True
    overwrite_existing: bool = False

    @field_validator("slug", mode="before")
    @classmethod
    def normalize_blank_slug(cls, value: Any) -> Any:
        """Convert empty or whitespace-only slug strings to ``None`` before validation."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str | None) -> str | None:
        """Validate explicit production slug format and reserved words."""
        if value is None:
            return None
        return validate_report_slug(value)


class PublishToProdResponse(BaseModel):
    """Outcome returned after pushing a local benchmark report to production."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    slug: str | None = None
    is_public: bool
    target_base_url: str
    remote_url: str
    action: Literal["created", "updated"]
