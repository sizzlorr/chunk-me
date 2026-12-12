"""Add per-side ablation config JSONB columns and allow mode='ablation'.

Revision ID: 0002_ablation_configs
Revises: 0001_initial_schema
Create Date: 2026-12-11 22:45:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_ablation_configs"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Allow ``mode='ablation'`` and add nullable ``config_a`` / ``config_b`` JSONB columns."""
    op.drop_constraint(op.f("ck_arena_runs_mode_valid"), "arena_runs", type_="check")
    op.create_check_constraint(
        op.f("ck_arena_runs_mode_valid"),
        "arena_runs",
        "mode IN ('model_comparison', 'strategy_comparison', 'ablation')",
    )
    op.add_column(
        "arena_runs",
        sa.Column("config_a", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "arena_runs",
        sa.Column("config_b", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    """Remove ``config_a`` / ``config_b`` columns and restore original mode constraint."""
    op.drop_column("arena_runs", "config_b")
    op.drop_column("arena_runs", "config_a")
    op.drop_constraint(op.f("ck_arena_runs_mode_valid"), "arena_runs", type_="check")
    op.create_check_constraint(
        op.f("ck_arena_runs_mode_valid"),
        "arena_runs",
        "mode IN ('model_comparison', 'strategy_comparison')",
    )
