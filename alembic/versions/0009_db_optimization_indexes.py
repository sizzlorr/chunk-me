"""Optimize indexes and add documents.has_cleaned_text generated column.

Revision ID: 0009_db_optimization_indexes
Revises: 0008_doc_custom_instructions
Create Date: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_db_optimization_indexes"
down_revision: str | None = "0008_doc_custom_instructions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add generated has_cleaned_text flag, drop redundant/unused indexes, create optimized ones."""
    op.add_column(
        "documents",
        sa.Column(
            "has_cleaned_text",
            sa.Boolean(),
            sa.Computed("cleaned_raw_text IS NOT NULL AND cleaned_raw_text <> ''", persisted=True),
            nullable=False,
        ),
    )

    # Drop strictly redundant or zero-scan indexes.
    op.drop_index("ix_document_indexes_document_id", table_name="document_indexes")
    op.drop_index("ix_document_figures_document_id", table_name="document_figures")
    op.drop_index("ix_document_figures_image_sha256", table_name="document_figures")
    op.drop_index("ix_documents_sha256", table_name="documents")
    op.drop_index("ix_documents_expires_at", table_name="documents")
    op.drop_index("ix_documents_is_demo", table_name="documents")
    op.drop_index("ix_arena_runs_batch_id", table_name="arena_runs")
    op.drop_index("ix_benchmark_reports_is_public", table_name="benchmark_reports")
    op.drop_index("ix_config_presets_kind", table_name="config_presets")
    op.drop_index("ix_config_presets_is_public", table_name="config_presets")
    op.drop_index("ix_config_presets_created_at", table_name="config_presets")
    op.drop_index("ix_chunks_tsv_gin", table_name="chunks")

    # Create targeted FK, composite, and partial indexes.
    op.create_index(
        "ix_documents_session_expires_at",
        "documents",
        ["expires_at"],
        unique=False,
        postgresql_where=sa.text("is_demo IS FALSE AND expires_at IS NOT NULL"),
    )
    op.create_index(
        "ix_documents_is_demo_created_at",
        "documents",
        [sa.text("created_at DESC")],
        unique=False,
        postgresql_where=sa.text("is_demo IS TRUE"),
    )
    op.create_index(
        "ix_document_indexes_active_status_created_at",
        "document_indexes",
        ["created_at"],
        unique=False,
        postgresql_where=sa.text("status IN ('pending', 'running')"),
    )
    op.create_index(
        "ix_chunks_index_id_chunk_index_embedded",
        "chunks",
        ["index_id", "chunk_index", "id"],
        unique=False,
        postgresql_where=sa.text("embedding IS NOT NULL"),
    )
    op.create_index(
        "ix_chunks_tsv_gin",
        "chunks",
        ["tsv"],
        unique=False,
        postgresql_using="gin",
        postgresql_where=sa.text("embedding IS NOT NULL"),
    )
    op.create_index(
        "ix_arena_runs_index_a_id",
        "arena_runs",
        ["index_a_id"],
        unique=False,
    )
    op.create_index(
        "ix_arena_runs_index_b_id",
        "arena_runs",
        ["index_b_id"],
        unique=False,
        postgresql_where=sa.text("index_b_id IS NOT NULL"),
    )
    op.create_index(
        "ix_arena_runs_doc_session_created",
        "arena_runs",
        ["document_id", "session_id", sa.text("created_at DESC"), sa.text("id DESC")],
        unique=False,
    )
    op.create_index(
        "ix_benchmark_reports_public_created",
        "benchmark_reports",
        [sa.text("created_at DESC"), sa.text("id DESC")],
        unique=False,
        postgresql_where=sa.text("is_public IS TRUE"),
    )
    op.create_index(
        "ix_config_presets_kind_public_updated",
        "config_presets",
        ["kind", sa.text("is_public DESC"), sa.text("updated_at DESC"), sa.text("id DESC")],
        unique=False,
    )


def downgrade() -> None:
    """Revert M24 indexes and drop documents.has_cleaned_text."""
    op.drop_index("ix_config_presets_kind_public_updated", table_name="config_presets")
    op.drop_index("ix_benchmark_reports_public_created", table_name="benchmark_reports")
    op.drop_index("ix_arena_runs_doc_session_created", table_name="arena_runs")
    op.drop_index("ix_arena_runs_index_b_id", table_name="arena_runs")
    op.drop_index("ix_arena_runs_index_a_id", table_name="arena_runs")
    op.drop_index("ix_chunks_tsv_gin", table_name="chunks")
    op.drop_index("ix_chunks_index_id_chunk_index_embedded", table_name="chunks")
    op.drop_index("ix_document_indexes_active_status_created_at", table_name="document_indexes")
    op.drop_index("ix_documents_is_demo_created_at", table_name="documents")
    op.drop_index("ix_documents_session_expires_at", table_name="documents")

    op.create_index("ix_chunks_tsv_gin", "chunks", ["tsv"], unique=False, postgresql_using="gin")
    op.create_index("ix_config_presets_created_at", "config_presets", ["created_at"], unique=False)
    op.create_index("ix_config_presets_is_public", "config_presets", ["is_public"], unique=False)
    op.create_index("ix_config_presets_kind", "config_presets", ["kind"], unique=False)
    op.create_index(
        "ix_benchmark_reports_is_public", "benchmark_reports", ["is_public"], unique=False
    )
    op.create_index("ix_arena_runs_batch_id", "arena_runs", ["batch_id"], unique=False)
    op.create_index("ix_documents_is_demo", "documents", ["is_demo"], unique=False)
    op.create_index("ix_documents_expires_at", "documents", ["expires_at"], unique=False)
    op.create_index("ix_documents_sha256", "documents", ["sha256"], unique=False)
    op.create_index(
        "ix_document_figures_image_sha256", "document_figures", ["image_sha256"], unique=False
    )
    op.create_index(
        "ix_document_figures_document_id", "document_figures", ["document_id"], unique=False
    )
    op.create_index(
        "ix_document_indexes_document_id", "document_indexes", ["document_id"], unique=False
    )

    op.drop_column("documents", "has_cleaned_text")
