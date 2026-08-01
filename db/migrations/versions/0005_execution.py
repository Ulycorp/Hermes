"""Phase 5 - execution : tables orders et positions.

Trois contraintes d'unicite portent l'idempotence de bout en bout
(PLAN section 64) : `execution_request_id`, `client_order_id`, `approval_id`.
Un jeton d'approbation ne peut financer qu'un seul ordre.

Revision ID: 0005_execution
Revises: 0004_risk
Create Date: 2026-07-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_execution"
down_revision: str | None = "0004_risk"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ORDER_STATUS = (
    "'PENDING', 'SUBMITTED', 'FILLED', 'CANCELLED', 'REJECTED', 'EXPIRED', 'UNKNOWN'"
)
_SIDES = "'BUY', 'SELL'"
_TYPES = "'MARKET', 'LIMIT'"
_POSITION_STATES = (
    "'PENDING', 'OPEN', 'MODIFICATION_PENDING', 'CLOSING', 'CLOSED', 'ERROR'"
)


def upgrade() -> None:
    op.create_table(
        "orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("execution_request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("client_order_id", sa.String(length=64), nullable=False),
        sa.Column("approval_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("side", sa.String(length=8), nullable=False),
        sa.Column("order_type", sa.String(length=16), nullable=False),
        sa.Column("quantity", sa.Numeric(20, 4), nullable=False),
        sa.Column("filled_quantity", sa.Numeric(20, 4), nullable=False),
        sa.Column("requested_price", sa.Numeric(18, 8), nullable=False),
        sa.Column("filled_price", sa.Numeric(18, 8), nullable=True),
        sa.Column("stop", sa.Numeric(18, 8), nullable=False),
        sa.Column("target", sa.Numeric(18, 8), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("broker_order_id", sa.String(length=64), nullable=True),
        sa.Column("broker_position_id", sa.String(length=64), nullable=True),
        sa.Column("reject_reason", sa.String(length=255), nullable=True),
        sa.Column("slippage", sa.Numeric(18, 8), nullable=True),
        sa.Column("slippage_breach", sa.Boolean(), nullable=False),
        sa.Column("needs_reconciliation", sa.Boolean(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("filled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_orders"),
        # Idempotence de bout en bout (PLAN section 64).
        sa.UniqueConstraint("execution_request_id", name="uq_orders_execution_request_id"),
        sa.UniqueConstraint("client_order_id", name="uq_orders_client_order_id"),
        # Un jeton d'approbation ne finance qu'un seul ordre (MASTER section 9).
        sa.UniqueConstraint("approval_id", name="uq_orders_approval_id"),
        sa.CheckConstraint("quantity > 0", name="quantity_positive"),
        sa.CheckConstraint(f"status IN ({_ORDER_STATUS})", name="status_allowed"),
        sa.CheckConstraint(f"side IN ({_SIDES})", name="side_allowed"),
        sa.CheckConstraint(f"order_type IN ({_TYPES})", name="type_allowed"),
    )
    op.create_index("ix_orders_decision_id", "orders", ["decision_id"])
    op.create_index("ix_orders_status_created_at", "orders", ["status", "created_at"])
    op.create_index("ix_orders_needs_reconciliation", "orders", ["needs_reconciliation"])

    op.create_table(
        "positions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("correlation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("decision_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("setup_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("pair", sa.String(length=16), nullable=False),
        sa.Column("direction", sa.String(length=8), nullable=False),
        sa.Column("state", sa.String(length=24), nullable=False),
        sa.Column("quantity", sa.Numeric(20, 4), nullable=False),
        sa.Column("requested_entry", sa.Numeric(18, 8), nullable=True),
        sa.Column("filled_entry", sa.Numeric(18, 8), nullable=True),
        sa.Column("stop", sa.Numeric(18, 8), nullable=True),
        sa.Column("target", sa.Numeric(18, 8), nullable=True),
        sa.Column("broker_position_id", sa.String(length=64), nullable=True),
        sa.Column("client_order_id", sa.String(length=64), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("realized_pnl", sa.Numeric(18, 2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("slippage", sa.Numeric(18, 8), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_positions"),
        sa.UniqueConstraint("broker_position_id", name="uq_positions_broker_position_id"),
        sa.CheckConstraint("quantity >= 0", name="quantity_positive"),
        sa.CheckConstraint(f"state IN ({_POSITION_STATES})", name="state_allowed"),
    )
    op.create_index("ix_positions_state_opened_at", "positions", ["state", "opened_at"])
    op.create_index("ix_positions_decision_id", "positions", ["decision_id"])


def downgrade() -> None:
    op.drop_index("ix_positions_decision_id", table_name="positions")
    op.drop_index("ix_positions_state_opened_at", table_name="positions")
    op.drop_table("positions")

    op.drop_index("ix_orders_needs_reconciliation", table_name="orders")
    op.drop_index("ix_orders_status_created_at", table_name="orders")
    op.drop_index("ix_orders_decision_id", table_name="orders")
    op.drop_table("orders")
