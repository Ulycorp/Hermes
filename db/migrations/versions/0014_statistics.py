"""Etape 4 - statistiques segmentees, regulateur et revues (plan section 17).

Quatre tables de statistiques plutot qu'une seule avec une colonne
`dimension` : chaque segment est interroge seul, et ranger une session dans
les statistiques de paires devient impossible plutot que silencieux.

Toutes les mesures derivees sont nullables, et `calibration_snapshots` va plus
loin avec `(sample_size = 0) = (brier_score IS NULL)` : zero est le score de
Brier **parfait**, l'ecrire faute de donnees dirait exactement l'inverse de la
realite.

`risk_regulator_states` ne porte aucune colonne decrivant une strategie : le
regulateur ne touche qu'au multiplicateur de risque (plan section 17.7).

Revision ID: 0014_statistics
Revises: 0013_routine_ops
Create Date: 2026-08-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014_statistics"
down_revision: str | None = "0013_routine_ops"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_REGULATOR_STATES = "'NORMAL', 'REDUCED', 'STOPPED_REVIEW'"

#: Les quatre segmentations de la section 17.4, dans l'ordre du document.
_STATISTICS_TABLES = (
    "session_statistics",
    "pair_statistics",
    "setup_statistics",
    "weekday_statistics",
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


def _create_statistics_table(table: str) -> None:
    op.create_table(
        table,
        *_timestamps(),
        sa.Column("segment", sa.String(length=64), nullable=False),
        sa.Column("computed_for", sa.Date(), nullable=False),
        sa.Column("sample_size", sa.Integer(), nullable=False),
        sa.Column("expectancy_r", sa.Numeric(14, 6), nullable=True),
        sa.Column("win_rate", sa.Numeric(6, 4), nullable=True),
        sa.Column("total_r", sa.Numeric(14, 6), nullable=False),
        sa.Column("max_drawdown_r", sa.Numeric(14, 6), nullable=True),
        sa.Column("confidence_low", sa.Numeric(14, 6), nullable=True),
        sa.Column("confidence_high", sa.Numeric(14, 6), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("segment", "computed_for", name=f"uq_{table}_segment_computed_for"),
        sa.CheckConstraint("sample_size >= 0", name="sample_size_positive"),
        sa.CheckConstraint("win_rate IS NULL OR win_rate BETWEEN 0 AND 1", name="win_rate_range"),
    )
    op.create_index(f"ix_{table}_computed_for", table, ["computed_for"])


def upgrade() -> None:
    # Les quatre tables ci-dessous ont la meme forme ; leurs noms restent
    # ecrits en clair pour qu'une recherche par nom de table les trouve :
    # "session_statistics", "pair_statistics", "setup_statistics",
    # "weekday_statistics".
    for table in _STATISTICS_TABLES:
        _create_statistics_table(table)

    op.create_table(
        "risk_regulator_states",
        *_timestamps(),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("multiplier", sa.Numeric(6, 4), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trading_date", name="uq_risk_regulator_states_trading_date"),
        sa.CheckConstraint(f"state IN ({_REGULATOR_STATES})", name="state_allowed"),
        sa.CheckConstraint("multiplier >= 0", name="multiplier_positive"),
    )

    op.create_table(
        "weekly_reviews",
        *_timestamps(),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("week_end", sa.Date(), nullable=False),
        sa.Column("brier_score", sa.Numeric(10, 6), nullable=True),
        sa.Column("quality_score_drift", sa.Numeric(12, 6), nullable=True),
        sa.Column("approved_by", sa.String(length=128), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("week_start", name="uq_weekly_reviews_week_start"),
        sa.CheckConstraint("week_end >= week_start", name="bounds_order"),
    )
    op.create_index("ix_weekly_reviews_generated_at", "weekly_reviews", ["generated_at"])

    op.create_table(
        "calibration_snapshots",
        *_timestamps(),
        sa.Column("scope", sa.String(length=64), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sample_size", sa.Integer(), nullable=False),
        sa.Column("brier_score", sa.Numeric(10, 6), nullable=True),
        sa.Column("mean_predicted", sa.Numeric(6, 4), nullable=True),
        sa.Column("mean_observed", sa.Numeric(6, 4), nullable=True),
        sa.Column("engine_version", sa.String(length=20), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "scope", "computed_at", name="uq_calibration_snapshots_scope_computed_at"
        ),
        sa.CheckConstraint("sample_size >= 0", name="sample_size_positive"),
        sa.CheckConstraint("(sample_size = 0) = (brier_score IS NULL)", name="score_needs_sample"),
        sa.CheckConstraint(
            "mean_predicted IS NULL OR mean_predicted BETWEEN 0 AND 1",
            name="mean_predicted_range",
        ),
        sa.CheckConstraint(
            "mean_observed IS NULL OR mean_observed BETWEEN 0 AND 1", name="mean_observed_range"
        ),
    )
    op.create_index(
        "ix_calibration_snapshots_computed_at", "calibration_snapshots", ["computed_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_calibration_snapshots_computed_at", table_name="calibration_snapshots")
    op.drop_table("calibration_snapshots")
    op.drop_index("ix_weekly_reviews_generated_at", table_name="weekly_reviews")
    op.drop_table("weekly_reviews")
    op.drop_table("risk_regulator_states")
    op.drop_index("ix_weekday_statistics_computed_for", table_name="weekday_statistics")
    op.drop_table("weekday_statistics")
    op.drop_index("ix_setup_statistics_computed_for", table_name="setup_statistics")
    op.drop_table("setup_statistics")
    op.drop_index("ix_pair_statistics_computed_for", table_name="pair_statistics")
    op.drop_table("pair_statistics")
    op.drop_index("ix_session_statistics_computed_for", table_name="session_statistics")
    op.drop_table("session_statistics")
