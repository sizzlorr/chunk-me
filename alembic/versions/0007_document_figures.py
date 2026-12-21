"""Add document_figures table for extracted PDF diagrams and cached Vision captions.

Revision ID: 0007_document_figures
Revises: 0006_arena_batch_metadata
Create Date: 2026-12-21 17:15:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_document_figures"
down_revision: str | Sequence[str] | None = "0006_arena_batch_metadata"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create ``document_figures`` with CASCADE FK to ``documents`` and SHA-256 index."""
    op.create_table(
        "document_figures",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("figure_id", sa.String(length=32), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("image_sha256", sa.String(length=64), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("image_bytes", sa.LargeBinary(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("nearby_caption", sa.Text(), nullable=True),
        sa.Column("vision_description", sa.Text(), nullable=True),
        sa.Column("vision_model", sa.String(length=128), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("document_id", "figure_id", name="uq_document_figures_doc_figure_id"),
        sa.CheckConstraint("source_type IN ('raster', 'vector')", name="source_type_valid"),
    )
    op.create_index("ix_document_figures_document_id", "document_figures", ["document_id"])
    op.create_index("ix_document_figures_image_sha256", "document_figures", ["image_sha256"])


def downgrade() -> None:
    """Drop ``document_figures`` table and indexes."""
    op.drop_index("ix_document_figures_image_sha256", table_name="document_figures")
    op.drop_index("ix_document_figures_document_id", table_name="document_figures")
    op.drop_table("document_figures")
