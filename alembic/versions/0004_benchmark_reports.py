"""Add benchmark_reports table for persisted self-contained RAG benchmark snapshots.

Revision ID: 0004_benchmark_reports
Revises: 0003_cleaned_document_text
Create Date: 2026-12-18 12:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_benchmark_reports"
down_revision: str | Sequence[str] | None = "0003_cleaned_document_text"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create ``benchmark_reports`` with no cascading FKs to temporary session tables."""
    op.create_table(
        "benchmark_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=True),
        sa.Column("session_id", sa.String(length=128), nullable=True),
        sa.Column("is_public", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("document_filename", sa.String(length=255), nullable=False),
        sa.Column(
            "experiment_meta",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("conclusions_md", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_benchmark_reports")),
    )
    op.create_index("uq_benchmark_reports_slug", "benchmark_reports", ["slug"], unique=True)
    op.create_index(
        "ix_benchmark_reports_session_id",
        "benchmark_reports",
        ["session_id"],
        unique=False,
    )
    op.create_index(
        "ix_benchmark_reports_is_public",
        "benchmark_reports",
        ["is_public"],
        unique=False,
    )
    op.create_index(
        "ix_benchmark_reports_created_at",
        "benchmark_reports",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop ``benchmark_reports`` and its indexes."""
    op.drop_index("ix_benchmark_reports_created_at", table_name="benchmark_reports")
    op.drop_index("ix_benchmark_reports_is_public", table_name="benchmark_reports")
    op.drop_index("ix_benchmark_reports_session_id", table_name="benchmark_reports")
    op.drop_index("uq_benchmark_reports_slug", table_name="benchmark_reports")
    op.drop_table("benchmark_reports")
