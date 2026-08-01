"""Phase 4 - Risk Engine : tables risk_states et risk_evaluations.

Une ligne de `risk_states` par journee de trading (snapshot conserve,
PLAN section 48). Chaque evaluation est persistee, approbation ou refus
(sheet section 52).

Revision ID: 0004_risk
Revises: 0003_zones
Create Date: 2026-07-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_risk"
down_revision: str | None = "0003_zones"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LOCKS = (
    "'ACTIVE', 'WAITING', 'LOCKED_WIN', 'LOCKED_TWO_LOSSES', 'LOCKED_MAX_TRADES', "
    "'LOCKED_MAX_OPEN_POSITIONS', 'LOCKED_RISK_BUDGET', 'LOCKED_PORTFOLIO_RISK', 'KILL_SWITCH'"
)


def upgrade() -> None:
    op.create_table(
        "risk_states",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("reference_equity", sa.Numeric(18, 2), nullable=False),
        sa.Column("daily_risk_limit", sa.Numeric(18, 2), nullable=False),
        sa.Column("daily_risk_reserved", sa.Numeric(18, 2), nullable=False),
        sa.Column("daily_realized_loss", sa.Numeric(18, 2), nullable=False),
        sa.Column("new_trades_today", sa.Integer(), nullable=False),
        sa.Column("closed_wins_today", sa.Integer(), nullable=False),
        sa.Column("closed_losses_today", sa.Integer(), nullable=False),
        sa.Column("open_positions", sa.Integer(), nullable=False),
        sa.Column("lock_state", sa.String(length=32), nullable=False),
        sa.Column("lock_reason", sa.String(length=255), nullable=True),
        sa.Column("reset_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reservations", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("registered_trade_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("open_position_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("processed_closure_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("kill_switch_engaged", sa.Boolean(), nullable=False),
        sa.Column("state_version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_risk_states"),
        sa.UniqueConstraint("business_date", name="uq_risk_states_business_date"),
        sa.CheckConstraint(f"lock_state IN ({_LOCKS})", name="lock_allowed"),
        sa.CheckConstraint(
            "reference_equity > 0 AND daily_risk_limit >= 0 "
            "AND daily_risk_reserved >= 0 AND daily_realized_loss >= 0",
            name="amounts_positive",
        ),
    )

    op.create_table(
        "risk_evaluations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("proposal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("approved", sa.Boolean(), nullable=False),
        sa.Column("risk_pct", sa.Numeric(6, 3), nullable=True),
        sa.Column("risk_amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("position_size", sa.Numeric(18, 4), nullable=True),
        sa.Column("computed_rr", sa.Numeric(12, 6), nullable=True),
        sa.Column("reason", sa.String(length=64), nullable=False),
        sa.Column("rejected_codes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("failed_rules", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("checks", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("lock_state_before", sa.String(length=32), nullable=False),
        sa.Column("proposal", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("sizing", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("config_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("engine_version", sa.String(length=20), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_risk_evaluations"),
        sa.UniqueConstraint("proposal_id", "created_at", name="uq_risk_evaluations_proposal_at"),
    )
    op.create_index("ix_risk_evaluations_business_date", "risk_evaluations", ["business_date"])
    op.create_index(
        "ix_risk_evaluations_pair_created_at", "risk_evaluations", ["pair", "created_at"]
    )
    op.create_index("ix_risk_evaluations_decision_id", "risk_evaluations", ["decision_id"])


def downgrade() -> None:
    op.drop_index("ix_risk_evaluations_decision_id", table_name="risk_evaluations")
    op.drop_index("ix_risk_evaluations_pair_created_at", table_name="risk_evaluations")
    op.drop_index("ix_risk_evaluations_business_date", table_name="risk_evaluations")
    op.drop_table("risk_evaluations")
    op.drop_table("risk_states")
