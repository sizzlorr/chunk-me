"""Persist batch_id, batch_index, and batch_size on arena_runs for Arena feed grouping.

Revision ID: 0006_arena_batch_metadata
Revises: 0005_names_and_presets
Create Date: 2026-12-20 16:40:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_arena_batch_metadata"
down_revision: str | Sequence[str] | None = "0005_names_and_presets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add nullable batch metadata columns and index to ``arena_runs``."""
    op.add_column("arena_runs", sa.Column("batch_id", sa.String(length=64), nullable=True))
    op.add_column("arena_runs", sa.Column("batch_index", sa.Integer(), nullable=True))
    op.add_column("arena_runs", sa.Column("batch_size", sa.Integer(), nullable=True))
    op.create_index("ix_arena_runs_batch_id", "arena_runs", ["batch_id"], unique=False)


def downgrade() -> None:
    """Drop batch metadata index and columns from ``arena_runs``."""
    op.drop_index("ix_arena_runs_batch_id", table_name="arena_runs")
    op.drop_column("arena_runs", "batch_size")
    op.drop_column("arena_runs", "batch_index")
    op.drop_column("arena_runs", "batch_id")
