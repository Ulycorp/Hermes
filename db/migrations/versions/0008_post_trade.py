"""Phase 11 - post-trade : figeage a la cloture et rapports.

`unique(position_id)` sur les deux tables : une position n'a qu'un figeage et
qu'un rapport. C'est l'idempotence de MASTER section 30 appliquee au
post-trade — un `POSITION_CLOSED` rejoue ne produit pas un second rapport.

Revision ID: 0008_post_trade
Revises: 0007_monitoring
Create Date: 2026-08-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008_post_trade"
down_revision: str | None = "0007_monitoring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OUTCOMES = "'WIN', 'LOSS', 'FLAT'"


def upgrade() -> None:
    op.create_table(
        "trade_closure_snapshots",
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
        sa.Column("outcome", sa.String(length=8), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("position_id", name="uq_trade_closure_snapshots_position_id"),
        sa.CheckConstraint(f"outcome IN ({_OUTCOMES})", name="outcome_allowed"),
    )

    op.create_table(
        "post_trade_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("position_id", sa.String(length=64), nullable=False),
        sa.Column("setup_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("outcome", sa.String(length=8), nullable=False),
        sa.Column("decision_quality", sa.Integer(), nullable=False),
        sa.Column("fundamental", sa.String(length=16), nullable=False),
        sa.Column("technical", sa.String(length=16), nullable=False),
        sa.Column("entry_timing", sa.String(length=16), nullable=False),
        sa.Column("stop_quality", sa.String(length=16), nullable=False),
        sa.Column("target_quality", sa.String(length=20), nullable=False),
        sa.Column("sizing_quality", sa.String(length=16), nullable=False),
        sa.Column("execution_quality", sa.String(length=16), nullable=False),
        sa.Column("mae", sa.Numeric(18, 8), nullable=True),
        sa.Column("mfe", sa.Numeric(18, 8), nullable=True),
        sa.Column("time_in_trade_seconds", sa.Integer(), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("markdown", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("position_id", name="uq_post_trade_reports_position_id"),
        sa.CheckConstraint(f"outcome IN ({_OUTCOMES})", name="outcome_allowed"),
        sa.CheckConstraint("decision_quality BETWEEN 0 AND 100", name="decision_quality_bounded"),
    )
    op.create_index("ix_post_trade_reports_outcome", "post_trade_reports", ["outcome"])


def downgrade() -> None:
    op.drop_table("post_trade_reports")
    op.drop_table("trade_closure_snapshots")
