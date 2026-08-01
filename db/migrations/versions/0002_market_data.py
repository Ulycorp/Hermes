"""Phase 2 - market data : table market_candles.

Contrainte d'identite du document (PLAN section 22) :
    unique(pair, timeframe, open_time, source)

Revision ID: 0002_market_data
Revises: 0001_foundation
Create Date: 2026-07-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_market_data"
down_revision: str | None = "0001_foundation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TIMEFRAMES = "'M1', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1', 'W1'"


def upgrade() -> None:
    op.create_table(
        "market_candles",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("timeframe", sa.String(length=4), nullable=False),
        sa.Column("open_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("close_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Numeric(18, 8), nullable=False),
        sa.Column("high", sa.Numeric(18, 8), nullable=False),
        sa.Column("low", sa.Numeric(18, 8), nullable=False),
        sa.Column("close", sa.Numeric(18, 8), nullable=False),
        sa.Column("volume", sa.Numeric(20, 4), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_market_candles"),
        sa.UniqueConstraint(
            "pair", "timeframe", "open_time", "source", name="uq_market_candles_identity"
        ),
        sa.CheckConstraint("close_time > open_time", name="time_order"),
        sa.CheckConstraint(
            "low <= open AND low <= close AND high >= open AND high >= close AND low > 0",
            name="ohlc_coherent",
        ),
        sa.CheckConstraint("volume IS NULL OR volume >= 0", name="volume_positive"),
        sa.CheckConstraint(f"timeframe IN ({_TIMEFRAMES})", name="timeframe_allowed"),
    )
    op.create_index(
        "ix_market_candles_series_close_time",
        "market_candles",
        ["pair", "timeframe", "close_time"],
    )


def downgrade() -> None:
    op.drop_index("ix_market_candles_series_close_time", table_name="market_candles")
    op.drop_table("market_candles")
