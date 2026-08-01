"""Etape 4 - carte intraday et protocole post-news (plan sections 9 et 10).

Trois contraintes portent ici plus que du rangement :

- `unique(pair, valid_for, type)` sur `intraday_levels` : il n'y a qu'un PDH
  par paire et par journee. Recalculer la carte met a jour la ligne, donc
  `touched_at` et `broken_at` deja observes ne sont pas perdus ;
- `(status = 'FRESH') = (value IS NOT NULL)` sur les VWAP : le spot Forex n'a
  pas de volume centralise, et un VWAP calcule sur un volume absent ou
  synthetique serait un niveau que personne ne regarde. La base ne doit pas
  pouvoir en contenir un (plan section 9.6) ;
- `two_year_yield_move_bp IS NOT NULL OR contradiction IS NULL` sur les
  reactions : une contradiction ne se juge pas sans donnee de taux. Sans cette
  regle, une source absente se lirait « pas de contradiction », c'est-a-dire
  une confirmation fabriquee (plan section 10.5).

Revision ID: 0012_intraday
Revises: 0011_morning_brief
Create Date: 2026-08-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012_intraday"
down_revision: str | None = "0011_morning_brief"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LEVEL_TYPES = (
    "'PDH', 'PDL', 'ASIA_HIGH', 'ASIA_LOW', 'SESSION_HIGH', 'SESSION_LOW', "
    "'H4_OVERNIGHT_SUPPORT', 'H4_OVERNIGHT_RESISTANCE', 'SESSION_VWAP', "
    "'POST_NEWS_HIGH', 'POST_NEWS_LOW', 'POST_NEWS_RETEST', 'LIQUIDITY_POOL'"
)
_TIMEFRAMES = "'M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1', 'W1'"
_SESSIONS = "'ASIA', 'LONDON', 'OVERLAP', 'NEW_YORK', 'OFF_SESSION'"
_DATA_QUALITY = "'FRESH', 'STALE', 'MISSING', 'INCONSISTENT'"
_EVENT_TIERS = "'TIER_1', 'TIER_2', 'TIER_3'"
_DIRECTIONS = "'LONG', 'SHORT'"
_POST_NEWS_STATES = (
    "'PRE_EVENT_BLACKOUT', 'EVENT_RELEASED', 'SPIKE_OBSERVATION', 'REACTION_ANALYSIS', "
    "'PLAN_UPDATED', 'WAIT_TECHNICAL_RETEST', 'READY', 'EXPIRED'"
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
        "intraday_levels",
        *_timestamps(),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("type", sa.String(length=24), nullable=False),
        sa.Column("price", sa.Numeric(18, 8), nullable=False),
        sa.Column("valid_for", sa.Date(), nullable=False),
        sa.Column("source_timeframe", sa.String(length=4), nullable=True),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("zone_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("touched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("broken_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "pair", "valid_for", "type", name="uq_intraday_levels_pair_valid_for_type"
        ),
        sa.CheckConstraint(f"type IN ({_LEVEL_TYPES})", name="type_allowed"),
        sa.CheckConstraint(
            f"source_timeframe IS NULL OR source_timeframe IN ({_TIMEFRAMES})",
            name="timeframe_allowed",
        ),
        sa.CheckConstraint("price > 0", name="price_positive"),
        sa.CheckConstraint("score IS NULL OR score BETWEEN 0 AND 100", name="score_range"),
    )
    op.create_index("ix_intraday_levels_valid_for_pair", "intraday_levels", ["valid_for", "pair"])

    op.create_table(
        "session_ranges",
        *_timestamps(),
        sa.Column("trading_day_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("session", sa.String(length=16), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("high", sa.Numeric(18, 8), nullable=False),
        sa.Column("low", sa.Numeric(18, 8), nullable=False),
        sa.Column("range_size", sa.Numeric(18, 8), nullable=False),
        sa.Column("range_size_atr", sa.Numeric(12, 6), nullable=True),
        sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "trading_day_id",
            "pair",
            "session",
            name="uq_session_ranges_trading_day_id_pair_session",
        ),
        sa.CheckConstraint(f"session IN ({_SESSIONS})", name="session_allowed"),
        sa.CheckConstraint("high >= low AND low > 0", name="bounds_order"),
        sa.CheckConstraint("range_size >= 0", name="range_size_positive"),
    )
    op.create_index(
        "ix_session_ranges_trading_date_pair", "session_ranges", ["trading_date", "pair"]
    )

    op.create_table(
        "session_vwap_snapshots",
        *_timestamps(),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("value", sa.Numeric(18, 8), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("samples", sa.Integer(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "pair",
            "trading_date",
            "computed_at",
            name="uq_session_vwap_snapshots_pair_trading_date_computed_at",
        ),
        sa.CheckConstraint(f"status IN ({_DATA_QUALITY})", name="status_allowed"),
        sa.CheckConstraint("(status = 'FRESH') = (value IS NOT NULL)", name="value_matches_status"),
        sa.CheckConstraint("samples >= 0", name="samples_positive"),
    )
    op.create_index(
        "ix_session_vwap_snapshots_pair_trading_date",
        "session_vwap_snapshots",
        ["pair", "trading_date"],
    )

    op.create_table(
        "event_blackouts",
        *_timestamps(),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("tier", sa.String(length=8), nullable=False),
        sa.Column("scheduled_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("calendar_version", sa.String(length=20), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "event_id",
            "currency",
            "category",
            name="uq_event_blackouts_event_id_currency_category",
        ),
        sa.CheckConstraint(f"tier IN ({_EVENT_TIERS})", name="tier_allowed"),
        sa.CheckConstraint("ends_at > starts_at", name="bounds_order"),
    )
    op.create_index("ix_event_blackouts_window", "event_blackouts", ["starts_at", "ends_at"])
    op.create_index(
        "ix_event_blackouts_currency_scheduled_at_utc",
        "event_blackouts",
        ["currency", "scheduled_at_utc"],
    )

    op.create_table(
        "market_reactions",
        *_timestamps(),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("direction_currency", sa.String(length=8), nullable=True),
        sa.Column("direction_pair", sa.String(length=8), nullable=True),
        sa.Column("two_year_yield_move_bp", sa.Numeric(12, 4), nullable=True),
        sa.Column("amplitude", sa.Numeric(18, 8), nullable=True),
        sa.Column("amplitude_atr", sa.Numeric(12, 6), nullable=True),
        sa.Column("held", sa.Boolean(), nullable=True),
        sa.Column("retracement_pct", sa.Numeric(10, 4), nullable=True),
        sa.Column("contradiction", sa.Boolean(), nullable=True),
        sa.Column("surprise_proxy", sa.Numeric(12, 6), nullable=True),
        sa.Column("observed_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("observed_to", sa.DateTime(timezone=True), nullable=False),
        sa.Column("quality", sa.String(length=16), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_id", "pair", name="uq_market_reactions_event_id_pair"),
        sa.CheckConstraint(f"quality IN ({_DATA_QUALITY})", name="quality_allowed"),
        sa.CheckConstraint(
            f"direction_currency IS NULL OR direction_currency IN ({_DIRECTIONS})",
            name="direction_currency_allowed",
        ),
        sa.CheckConstraint(
            f"direction_pair IS NULL OR direction_pair IN ({_DIRECTIONS})",
            name="direction_pair_allowed",
        ),
        sa.CheckConstraint("observed_to > observed_from", name="bounds_order"),
        sa.CheckConstraint(
            "two_year_yield_move_bp IS NOT NULL OR contradiction IS NULL",
            name="contradiction_needs_rates",
        ),
    )
    op.create_index(
        "ix_market_reactions_pair_observed_from", "market_reactions", ["pair", "observed_from"]
    )

    op.create_table(
        "post_news_levels",
        *_timestamps(),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("post_news_high", sa.Numeric(18, 8), nullable=False),
        sa.Column("post_news_low", sa.Numeric(18, 8), nullable=False),
        sa.Column("impulse_origin", sa.Numeric(18, 8), nullable=False),
        sa.Column("first_retest_level", sa.Numeric(18, 8), nullable=True),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_id", "pair", name="uq_post_news_levels_event_id_pair"),
        sa.CheckConstraint(
            "post_news_high >= post_news_low AND post_news_low > 0", name="bounds_order"
        ),
    )
    op.create_index(
        "ix_post_news_levels_pair_computed_at", "post_news_levels", ["pair", "computed_at"]
    )

    op.create_table(
        "post_news_plans",
        *_timestamps(),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("updated_driver", sa.String(length=24), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_id", "pair", name="uq_post_news_plans_event_id_pair"),
        sa.CheckConstraint(f"state IN ({_POST_NEWS_STATES})", name="state_allowed"),
        sa.CheckConstraint(
            f"updated_driver IS NULL OR updated_driver IN ({_DRIVER_TYPES})",
            name="updated_driver_allowed",
        ),
        sa.CheckConstraint("valid_until > event_at", name="validity_order"),
    )
    op.create_index(
        "ix_post_news_plans_state_valid_until", "post_news_plans", ["state", "valid_until"]
    )


def downgrade() -> None:
    op.drop_index("ix_post_news_plans_state_valid_until", table_name="post_news_plans")
    op.drop_table("post_news_plans")
    op.drop_index("ix_post_news_levels_pair_computed_at", table_name="post_news_levels")
    op.drop_table("post_news_levels")
    op.drop_index("ix_market_reactions_pair_observed_from", table_name="market_reactions")
    op.drop_table("market_reactions")
    op.drop_index("ix_event_blackouts_currency_scheduled_at_utc", table_name="event_blackouts")
    op.drop_index("ix_event_blackouts_window", table_name="event_blackouts")
    op.drop_table("event_blackouts")
    op.drop_index(
        "ix_session_vwap_snapshots_pair_trading_date", table_name="session_vwap_snapshots"
    )
    op.drop_table("session_vwap_snapshots")
    op.drop_index("ix_session_ranges_trading_date_pair", table_name="session_ranges")
    op.drop_table("session_ranges")
    op.drop_index("ix_intraday_levels_valid_for_pair", table_name="intraday_levels")
    op.drop_table("intraday_levels")
