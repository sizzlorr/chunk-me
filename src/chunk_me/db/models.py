"""PostgreSQL + pgvector ORM models for ChunkMe."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    inspect,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, relationship

from chunk_me.db.base import Base, TimestampMixin

EMBEDDING_DIMENSIONS = 768


class Document(TimestampMixin, Base):
    """Normalized source document text and extracted structural metadata."""

    __tablename__ = "documents"
    __table_args__ = (
        Index(
            "ix_documents_session_expires_at",
            "expires_at",
            postgresql_where=text("is_demo IS FALSE AND expires_at IS NOT NULL"),
        ),
        Index(
            "ix_documents_is_demo_created_at",
            text("created_at DESC"),
            postgresql_where=text("is_demo IS TRUE"),
        ),
    )

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, Any]:
        return {"eager_defaults": True}

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    session_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    cleaned_raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    has_cleaned_text_flag: Mapped[bool] = mapped_column(
        "has_cleaned_text",
        Boolean,
        Computed("cleaned_raw_text IS NOT NULL AND cleaned_raw_text <> ''", persisted=True),
        nullable=False,
    )
    page_map: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    cleaned_page_map: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    features: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    profiler_thread_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    custom_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    indexes: Mapped[list["DocumentIndex"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    figures: Mapped[list["DocumentFigure"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    @property
    def has_cleaned_text(self) -> bool:
        """Return ``True`` when spatial header/footer cleanup produced cleaned Markdown."""
        state = inspect(self)
        if "cleaned_raw_text" not in state.unloaded:
            return bool(self.cleaned_raw_text)
        if "has_cleaned_text_flag" not in state.unloaded and self.has_cleaned_text_flag is not None:
            return bool(self.has_cleaned_text_flag)
        return False

    @property
    def figure_count(self) -> int:
        """Return extracted figure count from stored ``features`` without lazy-loading bytes."""
        if not self.features:
            return 0
        raw = self.features.get("figure_count")
        return int(raw) if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0 else 0


class DocumentFigure(TimestampMixin, Base):
    """Extracted PDF figure thumbnail and lazily cached multimodal Vision caption."""

    __tablename__ = "document_figures"
    __table_args__ = (
        UniqueConstraint("document_id", "figure_id", name="uq_document_figures_doc_figure_id"),
        CheckConstraint(
            "source_type IN ('raster', 'vector')",
            name="source_type_valid",
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    figure_id: Mapped[str] = mapped_column(String(32), nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    image_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    image_bytes: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    nearby_caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    vision_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    vision_model: Mapped[str | None] = mapped_column(String(128), nullable=True)

    document: Mapped["Document"] = relationship(back_populates="figures")


class DocumentIndex(TimestampMixin, Base):
    """One chunking-strategy index keyed canonically by ``(document_id, config_hash)``."""

    __tablename__ = "document_indexes"
    __table_args__ = (
        UniqueConstraint("document_id", "config_hash", name="uq_document_indexes_doc_config_hash"),
        CheckConstraint(
            "status IN ('pending', 'running', 'ready', 'failed')",
            name="status_valid",
        ),
        Index(
            "ix_document_indexes_active_status_created_at",
            "created_at",
            postgresql_where=text("status IN ('pending', 'running')"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    document_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    config_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    strategy: Mapped[str] = mapped_column(String(32), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    total_chunks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    embedded_chunks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    document: Mapped["Document"] = relationship(back_populates="indexes")
    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="index",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Chunk(TimestampMixin, Base):
    """Document chunk with optional parent-child link, 768d vector, and FTS tsvector."""

    __tablename__ = "chunks"
    __table_args__ = (
        CheckConstraint(
            "chunk_level IN ('standard', 'parent', 'child')",
            name="chunk_level_valid",
        ),
        Index("ix_chunks_index_id_chunk_level", "index_id", "chunk_level"),
        Index(
            "ix_chunks_index_id_chunk_index_embedded",
            "index_id",
            "chunk_index",
            "id",
            postgresql_where=text("embedding IS NOT NULL"),
        ),
        Index("ix_chunks_document_id", "document_id"),
        Index("ix_chunks_parent_chunk_id", "parent_chunk_id"),
        Index(
            "ix_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
            postgresql_where=text("embedding IS NOT NULL"),
        ),
        Index(
            "ix_chunks_tsv_gin",
            "tsv",
            postgresql_using="gin",
            postgresql_where=text("embedding IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    index_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("document_indexes.id", ondelete="CASCADE"),
        nullable=False,
    )
    document_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    parent_chunk_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("chunks.id", ondelete="CASCADE"),
        nullable=True,
    )
    chunk_level: Mapped[str] = mapped_column(String(16), default="standard", nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(EMBEDDING_DIMENSIONS),
        nullable=True,
    )
    tsv: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', content)", persisted=True),
        nullable=False,
    )

    index: Mapped["DocumentIndex"] = relationship(back_populates="chunks")


class ArenaRun(TimestampMixin, Base):
    """Persisted single-turn Arena comparison run, telemetry, and judge evaluation."""

    __tablename__ = "arena_runs"
    __table_args__ = (
        CheckConstraint(
            "mode IN ('model_comparison', 'strategy_comparison', 'ablation')",
            name="mode_valid",
        ),
        Index("ix_arena_runs_index_a_id", "index_a_id"),
        Index(
            "ix_arena_runs_index_b_id",
            "index_b_id",
            postgresql_where=text("index_b_id IS NOT NULL"),
        ),
        Index(
            "ix_arena_runs_doc_session_created",
            "document_id",
            "session_id",
            text("created_at DESC"),
            text("id DESC"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    session_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    document_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    index_a_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("document_indexes.id", ondelete="CASCADE"),
        nullable=False,
    )
    index_b_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("document_indexes.id", ondelete="CASCADE"),
        nullable=True,
    )
    model_a: Mapped[str] = mapped_column(String(128), nullable=False)
    model_b: Mapped[str] = mapped_column(String(128), nullable=False)
    retrieval_a: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    retrieval_b: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    response_a: Mapped[str] = mapped_column(Text, nullable=False)
    response_b: Mapped[str] = mapped_column(Text, nullable=False)
    metrics_a: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    metrics_b: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    eval_result: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    config_a: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    config_b: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    batch_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    batch_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    langfuse_trace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)


class BenchmarkReport(TimestampMixin, Base):
    """Persisted self-contained RAG benchmark snapshot & Markdown conclusions."""

    __tablename__ = "benchmark_reports"
    __table_args__ = (
        Index("uq_benchmark_reports_slug", "slug", unique=True),
        Index("ix_benchmark_reports_created_at", "created_at"),
        Index(
            "ix_benchmark_reports_public_created",
            text("created_at DESC"),
            text("id DESC"),
            postgresql_where=text("is_public IS TRUE"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    slug: Mapped[str | None] = mapped_column(String(80), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    is_public: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    document_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    experiment_meta: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=dict,
        server_default=text("'{}'::jsonb"),
        nullable=False,
    )
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    conclusions_md: Mapped[str] = mapped_column(
        Text,
        default="",
        server_default=text("''"),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class ConfigPreset(TimestampMixin, Base):
    """Document-agnostic reusable chunking or retrieval/pipeline configuration preset."""

    __tablename__ = "config_presets"
    __table_args__ = (
        CheckConstraint("kind IN ('chunking', 'pipeline')", name="kind_valid"),
        Index("ix_config_presets_session_id", "session_id"),
        Index(
            "ix_config_presets_kind_public_updated",
            "kind",
            text("is_public DESC"),
            text("updated_at DESC"),
            text("id DESC"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    session_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_public: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(
        Text,
        default="",
        server_default=text("''"),
        nullable=False,
    )
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
