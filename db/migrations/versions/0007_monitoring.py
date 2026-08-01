"""Phase 10 - monitoring : table position_snapshots.

Table **append-only** (PLAN section 94) : un instantane n'est jamais corrige,
un nouveau est pris. Le chemin de prix reconstruit en post-trade
(PLAN sections 100-101) n'a de valeur probante qu'a cette condition.

Revision ID: 0007_monitoring
Revises: 0006_hermes
Create Date: 2026-08-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_monitoring"
down_revision: str | None = "0006_hermes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "position_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("position_id", sa.String(length=64), nullable=False),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("mark", sa.Numeric(18, 8), nullable=False),
        sa.Column("mark_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry", sa.Numeric(18, 8), nullable=False),
        sa.Column("stop", sa.Numeric(18, 8), nullable=True),
        sa.Column("target", sa.Numeric(18, 8), nullable=True),
        sa.Column("quantity", sa.Numeric(20, 4), nullable=False),
        sa.Column("unrealized_pnl", sa.Numeric(20, 8), nullable=False),
        sa.Column("pnl_currency", sa.String(length=3), nullable=False),
        sa.Column("stop_distance", sa.Numeric(18, 8), nullable=True),
        sa.Column("target_distance", sa.Numeric(18, 8), nullable=True),
        sa.Column("r_multiple", sa.Numeric(12, 6), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("quantity >= 0", name="quantity_positive"),
    )
    op.create_index(
        "ix_position_snapshots_position_at", "position_snapshots", ["position_id", "at"]
    )


def downgrade() -> None:
    op.drop_table("position_snapshots")
