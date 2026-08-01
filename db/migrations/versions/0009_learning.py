"""Phases 12-13 - retrieval et apprentissage.

`trade_features` : vecteur structure indexe a la cloture, interroge par
**filtres SQL exacts** (PLAN section 106) — d'ou des colonnes reelles plutot
qu'un JSON opaque.

`lessons` et `strategy_proposals` : le cycle d'apprentissage. `approved` vaut
`false` a la creation et ne passe a `true` que par une action humaine :
l'invariant 9 (« aucune strategie auto-modifiante ») est structurel, pas
seulement documentaire.

Revision ID: 0009_learning
Revises: 0008_post_trade
Create Date: 2026-08-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009_learning"
down_revision: str | None = "0008_post_trade"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OUTCOMES = "'WIN', 'LOSS', 'FLAT'"
_LESSON_STATUS = (
    "'OBSERVATION', 'HYPOTHESIS', 'UNDER_TEST', 'VALIDATED', 'REJECTED', 'DEPRECATED'"
)
_AREAS = "'FUNDAMENTAL', 'TECHNICAL', 'RISK'"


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
        "trade_features",
        *_timestamps(),
        sa.Column("position_id", sa.String(length=64), nullable=False),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fundamental_regime", sa.String(length=64), nullable=True),
        sa.Column("fundamental_score", sa.Integer(), nullable=True),
        sa.Column("technical_regime", sa.String(length=16), nullable=True),
        sa.Column("setup_type", sa.String(length=64), nullable=True),
        sa.Column("atr_percentile", sa.Numeric(6, 4), nullable=True),
        sa.Column("volatility_state", sa.String(length=16), nullable=True),
        sa.Column("planned_rr", sa.Numeric(10, 4), nullable=True),
        sa.Column("nearest_obstacle_atr", sa.Numeric(10, 4), nullable=True),
        sa.Column("session", sa.String(length=16), nullable=True),
        sa.Column("macro_proximity_minutes", sa.Integer(), nullable=True),
        sa.Column("outcome", sa.String(length=8), nullable=False),
        sa.Column("realized_r", sa.Numeric(12, 6), nullable=True),
        sa.Column("decision_quality", sa.Integer(), nullable=True),
        sa.Column("timeframes", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("position_id", name="uq_trade_features_position_id"),
        sa.CheckConstraint(f"outcome IN ({_OUTCOMES})", name="outcome_allowed"),
    )
    op.create_index(
        "ix_trade_features_search", "trade_features", ["pair", "direction", "setup_type"]
    )
    op.create_index(
        "ix_trade_features_regime", "trade_features", ["technical_regime", "volatility_state"]
    )

    op.create_table(
        "lessons",
        *_timestamps(),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("strategy_area", sa.String(length=16), nullable=False),
        sa.Column("pattern", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(f"status IN ({_LESSON_STATUS})", name="status_allowed"),
        sa.CheckConstraint(f"strategy_area IN ({_AREAS})", name="area_allowed"),
    )
    op.create_index("ix_lessons_status", "lessons", ["status"])

    op.create_table(
        "strategy_proposals",
        *_timestamps(),
        sa.Column("lesson_id", sa.String(length=64), nullable=False),
        sa.Column("strategy_area", sa.String(length=16), nullable=False),
        sa.Column("current_version", sa.String(length=20), nullable=False),
        sa.Column("proposed_version", sa.String(length=20), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("evidence_count", sa.Integer(), nullable=False),
        sa.Column("demonstrated_effect", sa.Numeric(12, 6), nullable=True),
        sa.Column("approved", sa.Boolean(), nullable=False),
        sa.Column("approved_by", sa.String(length=128), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "lesson_id", "proposed_version", name="uq_strategy_proposals_lesson_version"
        ),
        sa.CheckConstraint(f"strategy_area IN ({_AREAS})", name="area_allowed"),
    )


def downgrade() -> None:
    op.drop_table("strategy_proposals")
    op.drop_table("lessons")
    op.drop_table("trade_features")
