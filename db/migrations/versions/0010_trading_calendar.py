"""Etape 4 - journee logique et machine de routine (plan section 4.2).

`trading_days` porte `unique(trading_date)` : la journee 23h00 -> 22h59:59
Paris est l'unite de compte du risque, des statistiques et du journal. Deux
lignes pour la meme date rendraient tous ces compteurs ambigus sans qu'aucun
ne se plaigne.

`daily_routines` porte `unique(trading_day_id)` : une journee n'a qu'une
machine d'etat. `state` (ce que la journee a fait) et `phase` (ce que dit
l'horloge) cohabitent volontairement — leur ecart est l'anomalie que la table
doit rendre visible.

Revision ID: 0010_trading_calendar
Revises: 0009_learning
Create Date: 2026-08-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_trading_calendar"
down_revision: str | None = "0009_learning"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TRADING_DAY_STATUS = "'OPEN', 'NO_TRADE_DEFAULT', 'CLOSED', 'FAILED'"
_ROUTINE_STATES = (
    "'CREATED', 'RESET_CHECKS', 'ASIA_SENTINEL', 'BRIEF_BUILDING', 'BRIEF_VALIDATED', "
    "'WATCHLIST_LOCKED', 'LONDON_PREOPEN', 'LONDON_PRIME', 'MIDDAY', 'US_BLACKOUT', "
    "'OVERLAP', 'NY_AFTERNOON', 'FOMC_OBSERVATION', 'ENTRY_CLOSED', 'FLATTENING', "
    "'JOURNALING', 'WEEKLY_REVIEW', 'COMPLETED', 'FAILED'"
)
_TRADING_PHASES = (
    "'RESET', 'ASIA_SENTINEL', 'MORNING_BRIEF', 'LONDON_PREOPEN', 'LONDON_PRIME', "
    "'MIDDAY', 'US_NEWS_BLACKOUT', 'LONDON_NY_OVERLAP', 'NY_AFTERNOON', "
    "'FOMC_OBSERVATION', 'ENTRY_CLOSED', 'PRE_FLAT', 'MANDATORY_FLAT', 'JOURNAL', "
    "'WEEKLY_REVIEW', 'CLOSED'"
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
        "trading_days",
        *_timestamps(),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("starts_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("routine_version", sa.String(length=20), nullable=False),
        sa.Column("risk_state_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("brief_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("blocked_reason", sa.String(length=255), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trading_date", name="uq_trading_days_trading_date"),
        sa.CheckConstraint(f"status IN ({_TRADING_DAY_STATUS})", name="status_allowed"),
        sa.CheckConstraint("ends_at_utc > starts_at_utc", name="bounds_order"),
    )
    op.create_index("ix_trading_days_status", "trading_days", ["status"])

    op.create_table(
        "daily_routines",
        *_timestamps(),
        sa.Column("trading_day_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("phase", sa.String(length=24), nullable=False),
        sa.Column("entered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trading_day_id", name="uq_daily_routines_trading_day_id"),
        sa.CheckConstraint(f"state IN ({_ROUTINE_STATES})", name="state_allowed"),
        sa.CheckConstraint(f"phase IN ({_TRADING_PHASES})", name="phase_allowed"),
    )
    op.create_index("ix_daily_routines_trading_date", "daily_routines", ["trading_date"])


def downgrade() -> None:
    op.drop_index("ix_daily_routines_trading_date", table_name="daily_routines")
    op.drop_table("daily_routines")
    op.drop_index("ix_trading_days_status", table_name="trading_days")
    op.drop_table("trading_days")
