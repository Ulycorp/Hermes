"""Etape 4 - operations de routine du soir (plan sections 14 et 16.3).

`time_stop_policies` materialise `effective_deadline`, qui est une propriete
du contrat : sans colonne, « quelles positions arrivent a echeance ? » se
repondrait par un balayage de toutes les lignes a chaque tick. La contrainte
`effective_deadline <= mandatory_flat_deadline` recopie la regle du document :
le flat obligatoire ne peut jamais etre depasse.

`flat_operations` est unique par `(trading_day_id, deadline)` : une echeance
de flat produit une operation et une seule. Les nouvelles tentatives
incrementent `attempts` sur la meme ligne.

`no_trade_decisions` n'a volontairement **aucune** unicite metier : plusieurs
refus par paire et par jour sont legitimes, ils n'ont ni le meme motif ni le
meme instant. C'est la cle primaire qui porte l'idempotence du rejeu.

Revision ID: 0013_routine_ops
Revises: 0012_intraday
Create Date: 2026-08-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013_routine_ops"
down_revision: str | None = "0012_intraday"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SESSIONS = "'ASIA', 'LONDON', 'OVERLAP', 'NEW_YORK', 'OFF_SESSION'"
_FLAT_OUTCOMES = "'NOTHING_TO_CLOSE', 'CLOSED', 'PARTIAL', 'FAILED'"
_NO_TRADE_REASONS = (
    "'BLACKOUT', 'NO_EDGE', 'RANGE_REGIME', 'LIQUIDITY_TIER', 'WINDOW_CLOSED', "
    "'BACKGROUND_VETO', 'RR_TOO_LOW', 'STOP_TOO_LARGE', 'CROSS_INCOHERENT', "
    "'RISK_LOCK', 'NO_CONFIRMATION', 'TIME_TO_FLAT_INSUFFICIENT', 'NOT_IN_WATCHLIST'"
)
_TRADING_PHASES = (
    "'RESET', 'ASIA_SENTINEL', 'MORNING_BRIEF', 'LONDON_PREOPEN', 'LONDON_PRIME', "
    "'MIDDAY', 'US_NEWS_BLACKOUT', 'LONDON_NY_OVERLAP', 'NY_AFTERNOON', "
    "'FOMC_OBSERVATION', 'ENTRY_CLOSED', 'PRE_FLAT', 'MANDATORY_FLAT', 'JOURNAL', "
    "'WEEKLY_REVIEW', 'CLOSED'"
)
_DRIVER_TYPES = (
    "'INFLATION', 'EMPLOYMENT', 'CENTRAL_BANK', 'RATES', 'RISK_ON', 'RISK_OFF', "
    "'COMMODITY', 'CHINA', 'TECHNICAL_LIQUIDITY', 'MIXED', 'NONE'"
)


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "time_stop_policies",
        *_timestamps(),
        sa.Column("position_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("setup_session", sa.String(length=16), nullable=False),
        sa.Column("session_end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("max_holding_deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("mandatory_flat_deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("position_id", name="uq_time_stop_policies_position_id"),
        sa.CheckConstraint(f"setup_session IN ({_SESSIONS})", name="setup_session_allowed"),
        sa.CheckConstraint(
            "effective_deadline <= mandatory_flat_deadline", name="flat_never_exceeded"
        ),
    )
    op.create_index(
        "ix_time_stop_policies_effective_deadline", "time_stop_policies", ["effective_deadline"]
    )

    op.create_table(
        "flat_operations",
        *_timestamps(),
        sa.Column("trading_day_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("positions_before", sa.Integer(), nullable=False),
        sa.Column("positions_after", sa.Integer(), nullable=False),
        sa.Column("orders_cancelled", sa.Integer(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("kill_switch_engaged", sa.Boolean(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "trading_day_id", "deadline", name="uq_flat_operations_trading_day_id_deadline"
        ),
        sa.CheckConstraint(f"outcome IN ({_FLAT_OUTCOMES})", name="outcome_allowed"),
        sa.CheckConstraint(
            "positions_before >= 0 AND positions_after >= 0 "
            "AND orders_cancelled >= 0 AND attempts >= 1",
            name="counters_positive",
        ),
    )
    op.create_index("ix_flat_operations_trading_date", "flat_operations", ["trading_date"])
    op.create_index("ix_flat_operations_outcome", "flat_operations", ["outcome"])

    op.create_table(
        "no_trade_decisions",
        *_timestamps(),
        sa.Column("trading_day_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("reason_code", sa.String(length=32), nullable=False),
        sa.Column("trading_phase", sa.String(length=24), nullable=False),
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("market_snapshot_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("counterfactual_tracking_enabled", sa.Boolean(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(f"reason_code IN ({_NO_TRADE_REASONS})", name="reason_code_allowed"),
        sa.CheckConstraint(f"trading_phase IN ({_TRADING_PHASES})", name="trading_phase_allowed"),
    )
    op.create_index(
        "ix_no_trade_decisions_trading_date_pair",
        "no_trade_decisions",
        ["trading_date", "pair"],
    )
    op.create_index("ix_no_trade_decisions_reason_code", "no_trade_decisions", ["reason_code"])
    op.create_index(
        "ix_no_trade_decisions_trading_day_id", "no_trade_decisions", ["trading_day_id"]
    )

    op.create_table(
        "daily_plan_reviews",
        *_timestamps(),
        sa.Column("trading_day_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("planned_driver", sa.String(length=24), nullable=False),
        sa.Column("observed_driver", sa.String(length=24), nullable=False),
        sa.Column("brief_accuracy", sa.Integer(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trading_day_id", name="uq_daily_plan_reviews_trading_day_id"),
        sa.CheckConstraint(f"planned_driver IN ({_DRIVER_TYPES})", name="planned_driver_allowed"),
        sa.CheckConstraint(
            f"observed_driver IN ({_DRIVER_TYPES})", name="observed_driver_allowed"
        ),
        sa.CheckConstraint("brief_accuracy BETWEEN 0 AND 100", name="brief_accuracy_range"),
    )
    op.create_index("ix_daily_plan_reviews_trading_date", "daily_plan_reviews", ["trading_date"])


def downgrade() -> None:
    op.drop_index("ix_daily_plan_reviews_trading_date", table_name="daily_plan_reviews")
    op.drop_table("daily_plan_reviews")
    op.drop_index("ix_no_trade_decisions_trading_day_id", table_name="no_trade_decisions")
    op.drop_index("ix_no_trade_decisions_reason_code", table_name="no_trade_decisions")
    op.drop_index("ix_no_trade_decisions_trading_date_pair", table_name="no_trade_decisions")
    op.drop_table("no_trade_decisions")
    op.drop_index("ix_flat_operations_outcome", table_name="flat_operations")
    op.drop_index("ix_flat_operations_trading_date", table_name="flat_operations")
    op.drop_table("flat_operations")
    op.drop_index("ix_time_stop_policies_effective_deadline", table_name="time_stop_policies")
    op.drop_table("time_stop_policies")
