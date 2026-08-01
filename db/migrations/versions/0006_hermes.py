"""Phase 7 - orchestrateur Hermes : decisions, setups, watch_conditions.

`decisions.id` porte le `decision_id` : la cle primaire est la garantie
d'idempotence (PLAN section 79, MASTER section 30). La decision complete est
conservee en JSONB (`payload`) : c'est la piece d'audit, l'issue du pipeline
(`outcome`) etant renseignee apres coup, jamais avant persistance.

Revision ID: 0006_hermes
Revises: 0005_execution
Create Date: 2026-08-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_hermes"
down_revision: str | None = "0005_execution"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DECISIONS = "'TRADE', 'WAIT', 'NO_TRADE', 'HOLD', 'MODIFY', 'CLOSE', 'CANCEL'"
_SETUP_STATES = (
    "'DISCOVERED', 'FUNDAMENTAL_VALIDATED', 'TECHNICAL_WAIT', 'READY_FOR_REVIEW', "
    "'APPROVED_BY_HERMES', 'RISK_REJECTED', 'RISK_APPROVED', 'ORDER_PENDING', "
    "'POSITION_OPEN', 'CANCELLED', 'INVALIDATED', 'EXPIRED', 'CLOSED', 'POST_ANALYZED'"
)
_WATCH_TYPES = (
    "'PRICE_IN_ZONE', 'PRICE_BREAKS_LEVEL', 'CANDLE_CLOSE', 'MACRO_EVENT', "
    "'SETUP_EXPIRY', 'VOLATILITY_THRESHOLD', 'SPREAD_THRESHOLD'"
)


def upgrade() -> None:
    op.create_table(
        "decisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("pair", sa.String(length=16), nullable=True),
        sa.Column("direction", sa.String(length=8), nullable=True),
        sa.Column("setup_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("position_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("entry", sa.Numeric(18, 8), nullable=True),
        sa.Column("stop", sa.Numeric(18, 8), nullable=True),
        sa.Column("target", sa.Numeric(18, 8), nullable=True),
        sa.Column("quality_score", sa.Integer(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=True),
        sa.Column("outcome_detail", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(f"decision IN ({_DECISIONS})", name="decision_allowed"),
    )
    op.create_index("ix_decisions_pair_decided_at", "decisions", ["pair", "decided_at"])
    op.create_index("ix_decisions_setup_id", "decisions", ["setup_id"])

    op.create_table(
        "setups",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("fundamental_thesis_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("technical_setup_type", sa.String(length=64), nullable=True),
        sa.Column("entry", sa.Numeric(18, 8), nullable=True),
        sa.Column("stop", sa.Numeric(18, 8), nullable=True),
        sa.Column("target", sa.Numeric(18, 8), nullable=True),
        sa.Column("rr", sa.Numeric(10, 4), nullable=True),
        sa.Column("strategy_fundamental", sa.String(length=20), nullable=False),
        sa.Column("strategy_technical", sa.String(length=20), nullable=False),
        sa.Column("strategy_risk", sa.String(length=20), nullable=False),
        sa.Column("invalidation_conditions", postgresql.JSONB(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(f"state IN ({_SETUP_STATES})", name="state_allowed"),
    )
    op.create_index("ix_setups_pair_state", "setups", ["pair", "state"])

    op.create_table(
        "watch_conditions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("setup_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("pair", sa.String(length=16), nullable=True),
        sa.Column("condition_payload", postgresql.JSONB(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_evaluated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(f"type IN ({_WATCH_TYPES})", name="type_allowed"),
    )
    op.create_index("ix_watch_conditions_active_pair", "watch_conditions", ["active", "pair"])
    op.create_index("ix_watch_conditions_setup_id", "watch_conditions", ["setup_id"])


def downgrade() -> None:
    op.drop_table("watch_conditions")
    op.drop_table("setups")
    op.drop_table("decisions")
