"""Etape 4 - Morning Brief et ses entrees (plan sections 4.4 a 4.7).

Le brief est le contexte obligatoire de la journee : `unique(trading_day_id)`
sur `morning_briefs` et sur `daily_watchlists` fait qu'une decision cite *le*
brief et *la* watchlist, pas un parmi plusieurs.

Deux choix d'identite meritent d'etre lus ensemble :

- `drivers_of_day` est unique par `(trading_day_id, valid_from)`. Un driver
  revise apres une publication majeure est une **nouvelle** ligne : la trace
  doit montrer que le recit du marche a change, et quand ;
- `watchlist_entries` est unique par `(trading_day_id, pair)` et non par
  `(watchlist_id, pair)`. L'identite d'une entree survit ainsi a une
  reecriture de la watchlist, donc son statut n'est jamais duplique.

Revision ID: 0011_morning_brief
Revises: 0010_trading_calendar
Create Date: 2026-08-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011_morning_brief"
down_revision: str | None = "0010_trading_calendar"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DRIVER_TYPES = (
    "'INFLATION', 'EMPLOYMENT', 'CENTRAL_BANK', 'RATES', 'RISK_ON', 'RISK_OFF', "
    "'COMMODITY', 'CHINA', 'TECHNICAL_LIQUIDITY', 'MIXED', 'NONE'"
)
_DATA_QUALITY = "'FRESH', 'STALE', 'MISSING', 'INCONSISTENT'"
_FUNDAMENTAL_BIAS = "'BULLISH', 'BEARISH', 'NEUTRAL'"
_VETO_STRENGTH = "'NONE', 'SOFT', 'HARD'"
_LIQUIDITY_TIERS = "'TIER_1', 'TIER_2', 'TIER_3'"
_WATCHLIST_ENTRY_STATUS = "'PLANNED', 'ARMED', 'TRIGGERED', 'INVALIDATED', 'EXPIRED'"

#: Bornes de la watchlist (plan section 4.6) : « un grand trader ne regarde pas
#: 20 paires — il en choisit 4 le matin ». Recopiees en litteral parce qu'une
#: migration est un instantane fige, pas une lecture de la configuration.
_MIN_WATCHLIST_SIZE = 3
_MAX_WATCHLIST_SIZE = 6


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
        "asia_session_summaries",
        *_timestamps(),
        sa.Column("trading_day_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("observed_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("observed_to", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trading_day_id", name="uq_asia_session_summaries_trading_day_id"),
        sa.CheckConstraint("observed_to > observed_from", name="bounds_order"),
    )
    op.create_index(
        "ix_asia_session_summaries_trading_date", "asia_session_summaries", ["trading_date"]
    )

    op.create_table(
        "morning_briefs",
        *_timestamps(),
        sa.Column("trading_day_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("asia_summary_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("driver_of_day_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("watchlist_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("validated_by_hermes_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trading_day_id", name="uq_morning_briefs_trading_day_id"),
    )
    op.create_index("ix_morning_briefs_trading_date", "morning_briefs", ["trading_date"])

    op.create_table(
        "drivers_of_day",
        *_timestamps(),
        sa.Column("trading_day_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("driver_type", sa.String(length=24), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "trading_day_id", "valid_from", name="uq_drivers_of_day_trading_day_id_valid_from"
        ),
        sa.CheckConstraint(f"driver_type IN ({_DRIVER_TYPES})", name="driver_type_allowed"),
        sa.CheckConstraint("confidence BETWEEN 0 AND 1", name="confidence_range"),
    )
    op.create_index("ix_drivers_of_day_trading_date", "drivers_of_day", ["trading_date"])

    op.create_table(
        "currency_intraday_scores",
        *_timestamps(),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_score", sa.Numeric(10, 4), nullable=False),
        sa.Column("tactical_score", sa.Numeric(10, 4), nullable=False),
        sa.Column("event_score_delta", sa.Numeric(10, 4), nullable=True),
        sa.Column("tactical_score_delta", sa.Numeric(10, 4), nullable=True),
        sa.Column("decayed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("event_score_decayed", sa.Numeric(10, 4), nullable=True),
        sa.Column("tactical_score_decayed", sa.Numeric(10, 4), nullable=True),
        sa.Column("data_quality", sa.String(length=16), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "currency", "computed_at", name="uq_currency_intraday_scores_currency_computed_at"
        ),
        sa.CheckConstraint(f"data_quality IN ({_DATA_QUALITY})", name="data_quality_allowed"),
    )
    op.create_index(
        "ix_currency_intraday_scores_currency_computed_at",
        "currency_intraday_scores",
        ["currency", "computed_at"],
    )

    op.create_table(
        "background_biases",
        *_timestamps(),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("veto", sa.String(length=8), nullable=False),
        sa.Column("updated_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "currency", "updated_at_utc", name="uq_background_biases_currency_updated_at_utc"
        ),
        sa.CheckConstraint(f"direction IN ({_FUNDAMENTAL_BIAS})", name="direction_allowed"),
        sa.CheckConstraint(f"veto IN ({_VETO_STRENGTH})", name="veto_allowed"),
        sa.CheckConstraint("valid_until > updated_at_utc", name="validity_order"),
    )
    op.create_index(
        "ix_background_biases_currency_valid_until",
        "background_biases",
        ["currency", "valid_until"],
    )

    op.create_table(
        "daily_watchlists",
        *_timestamps(),
        sa.Column("trading_day_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("entry_count", sa.Integer(), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("change_reason", sa.Text(), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trading_day_id", name="uq_daily_watchlists_trading_day_id"),
        sa.CheckConstraint(
            f"entry_count BETWEEN {_MIN_WATCHLIST_SIZE} AND {_MAX_WATCHLIST_SIZE}",
            name="entry_count_range",
        ),
        sa.CheckConstraint(
            "changed_at IS NULL OR change_reason IS NOT NULL", name="change_justified"
        ),
    )
    op.create_index("ix_daily_watchlists_trading_date", "daily_watchlists", ["trading_date"])

    op.create_table(
        "watchlist_entries",
        *_timestamps(),
        sa.Column("watchlist_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trading_day_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("liquidity_tier", sa.String(length=8), nullable=False),
        sa.Column("driver_alignment", sa.String(length=255), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("conditional_plan_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("allowed_sessions", postgresql.JSONB(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "trading_day_id", "pair", name="uq_watchlist_entries_trading_day_id_pair"
        ),
        sa.CheckConstraint(
            f"liquidity_tier IN ({_LIQUIDITY_TIERS})", name="liquidity_tier_allowed"
        ),
        sa.CheckConstraint(f"status IN ({_WATCHLIST_ENTRY_STATUS})", name="status_allowed"),
        sa.CheckConstraint(f"rank BETWEEN 1 AND {_MAX_WATCHLIST_SIZE}", name="rank_range"),
    )
    op.create_index("ix_watchlist_entries_watchlist_id", "watchlist_entries", ["watchlist_id"])
    op.create_index(
        "ix_watchlist_entries_trading_date_pair", "watchlist_entries", ["trading_date", "pair"]
    )

    op.create_table(
        "conditional_plans",
        *_timestamps(),
        sa.Column("trading_day_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "trading_day_id",
            "pair",
            "valid_from",
            name="uq_conditional_plans_trading_day_id_pair_valid_from",
        ),
        sa.CheckConstraint("expires_at > valid_from", name="validity_order"),
    )
    op.create_index(
        "ix_conditional_plans_pair_valid_from", "conditional_plans", ["pair", "valid_from"]
    )


def downgrade() -> None:
    op.drop_index("ix_conditional_plans_pair_valid_from", table_name="conditional_plans")
    op.drop_table("conditional_plans")
    op.drop_index("ix_watchlist_entries_trading_date_pair", table_name="watchlist_entries")
    op.drop_index("ix_watchlist_entries_watchlist_id", table_name="watchlist_entries")
    op.drop_table("watchlist_entries")
    op.drop_index("ix_daily_watchlists_trading_date", table_name="daily_watchlists")
    op.drop_table("daily_watchlists")
    op.drop_index("ix_background_biases_currency_valid_until", table_name="background_biases")
    op.drop_table("background_biases")
    op.drop_index(
        "ix_currency_intraday_scores_currency_computed_at", table_name="currency_intraday_scores"
    )
    op.drop_table("currency_intraday_scores")
    op.drop_index("ix_drivers_of_day_trading_date", table_name="drivers_of_day")
    op.drop_table("drivers_of_day")
    op.drop_index("ix_morning_briefs_trading_date", table_name="morning_briefs")
    op.drop_table("morning_briefs")
    op.drop_index(
        "ix_asia_session_summaries_trading_date", table_name="asia_session_summaries"
    )
    op.drop_table("asia_session_summaries")
