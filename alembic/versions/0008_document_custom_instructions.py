"""Add nullable custom_instructions column on documents.

Revision ID: 0008_doc_custom_instructions
Revises: 0007_document_figures
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_doc_custom_instructions"
down_revision: str | None = "0007_document_figures"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add nullable TEXT custom_instructions column to documents."""
    op.add_column(
        "documents",
        sa.Column("custom_instructions", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    """Remove custom_instructions column from documents."""
    op.drop_column("documents", "custom_instructions")
