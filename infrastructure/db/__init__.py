"""Acces PostgreSQL : source de verite operationnelle (MASTER section 16)."""

from infrastructure.db.base import Base, TimestampedTable
from infrastructure.db.health import DEPENDENCY_NAME, check_database
from infrastructure.db.models import (
    AuditLogRow,
    EventRow,
    LessonRow,
    OrderRow,
    PositionRow,
    PositionSnapshotRow,
    PostTradeReportRow,
    StrategyProposalRow,
    StrategyVersionRow,
    SystemHealthRow,
    TradeClosureSnapshotRow,
    TradeFeaturesRow,
)
from infrastructure.db.session import create_engine, create_session_factory, session_scope

__all__ = [
    "DEPENDENCY_NAME",
    "AuditLogRow",
    "Base",
    "EventRow",
    "LessonRow",
    "OrderRow",
    "PositionRow",
    "PositionSnapshotRow",
    "PostTradeReportRow",
    "StrategyProposalRow",
    "StrategyVersionRow",
    "SystemHealthRow",
    "TimestampedTable",
    "TradeClosureSnapshotRow",
    "TradeFeaturesRow",
    "check_database",
    "create_engine",
    "create_session_factory",
    "session_scope",
]
