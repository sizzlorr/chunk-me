"""Add nullable cleaned_raw_text and cleaned_page_map columns to documents.

Revision ID: 0003_cleaned_document_text
Revises: 0002_ablation_configs
Create Date: 2026-12-17 12:55:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_cleaned_document_text"
down_revision: str | Sequence[str] | None = "0002_ablation_configs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add nullable ``cleaned_raw_text`` and ``cleaned_page_map`` columns to ``documents``."""
    op.add_column("documents", sa.Column("cleaned_raw_text", sa.Text(), nullable=True))
    op.add_column(
        "documents",
        sa.Column("cleaned_page_map", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    """Drop ``cleaned_page_map`` and ``cleaned_raw_text`` from ``documents``."""
    op.drop_column("documents", "cleaned_page_map")
    op.drop_column("documents", "cleaned_raw_text")
