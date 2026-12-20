"""Add optional custom name to document_indexes and create config_presets table.

Revision ID: 0005_names_and_presets
Revises: 0004_benchmark_reports
Create Date: 2026-12-20 15:50:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_names_and_presets"
down_revision: str | Sequence[str] | None = "0004_benchmark_reports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add ``document_indexes.name`` and create ``config_presets``."""
    op.add_column(
        "document_indexes",
        sa.Column("name", sa.String(length=120), nullable=True),
    )

    op.create_table(
        "config_presets",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", sa.String(length=128), nullable=True),
        sa.Column("is_public", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
        sa.CheckConstraint(
            "kind IN ('chunking', 'pipeline')",
            name=op.f("ck_config_presets_kind_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_config_presets")),
    )
    op.create_index("ix_config_presets_kind", "config_presets", ["kind"], unique=False)
    op.create_index(
        "ix_config_presets_session_id",
        "config_presets",
        ["session_id"],
        unique=False,
    )
    op.create_index(
        "ix_config_presets_is_public",
        "config_presets",
        ["is_public"],
        unique=False,
    )
    op.create_index(
        "ix_config_presets_created_at",
        "config_presets",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop ``config_presets`` and ``document_indexes.name``."""
    op.drop_index("ix_config_presets_created_at", table_name="config_presets")
    op.drop_index("ix_config_presets_is_public", table_name="config_presets")
    op.drop_index("ix_config_presets_session_id", table_name="config_presets")
    op.drop_index("ix_config_presets_kind", table_name="config_presets")
    op.drop_table("config_presets")
    op.drop_column("document_indexes", "name")
