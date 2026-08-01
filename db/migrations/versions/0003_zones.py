"""Phase 3 - Zone Engine : table zones.

L'identifiant est le `zone_id` deterministe derive du niveau fondateur
(MASTER section 12) : un recalcul met a jour la ligne existante.

Revision ID: 0003_zones
Revises: 0002_market_data
Create Date: 2026-07-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_zones"
down_revision: str | None = "0002_market_data"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TIMEFRAMES = "'M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1', 'W1'"
_TYPES = "'SUPPORT', 'RESISTANCE', 'PIVOT'"
_STATUSES = "'CANDIDATE', 'ACTIVE', 'BROKEN', 'FLIPPED', 'EXPIRED'"


def upgrade() -> None:
    op.create_table(
        "zones",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("timeframe", sa.String(length=4), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("lower_bound", sa.Numeric(18, 8), nullable=False),
        sa.Column("upper_bound", sa.Numeric(18, 8), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("score_components", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("touch_count", sa.Integer(), nullable=False),
        sa.Column("reaction_count", sa.Integer(), nullable=False),
        sa.Column("max_reaction_atr", sa.Numeric(18, 8), nullable=True),
        sa.Column("role_flipped", sa.Boolean(), nullable=False),
        sa.Column("level_count", sa.Integer(), nullable=False),
        sa.Column("origins", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("confluence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_touch_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_reaction_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("broken_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("flipped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("computed_as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("algorithm_version", sa.String(length=20), nullable=False),
        sa.Column("engine_version", sa.String(length=20), nullable=False),
        sa.Column("config_fingerprint", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_zones"),
        sa.CheckConstraint("upper_bound > lower_bound", name="bounds_order"),
        sa.CheckConstraint("lower_bound > 0", name="bounds_positive"),
        sa.CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),
        sa.CheckConstraint(f"timeframe IN ({_TIMEFRAMES})", name="timeframe_allowed"),
        sa.CheckConstraint(f"type IN ({_TYPES})", name="type_allowed"),
        sa.CheckConstraint(f"status IN ({_STATUSES})", name="status_allowed"),
    )
    op.create_index("ix_zones_pair_timeframe_status", "zones", ["pair", "timeframe", "status"])
    op.create_index("ix_zones_pair_bounds", "zones", ["pair", "lower_bound", "upper_bound"])


def downgrade() -> None:
    op.drop_index("ix_zones_pair_bounds", table_name="zones")
    op.drop_index("ix_zones_pair_timeframe_status", table_name="zones")
    op.drop_table("zones")
