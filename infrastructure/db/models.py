"""Tables persistees.

Phase 1 (PLAN section 15) : strategy_versions, events, system_health,
audit_log. Phase 2 (PLAN section 22) : market_candles. Phase 3 (MASTER
section 12) : zones. Phase 4 (PLAN sections 46, 58 ; sheet section 52) :
risk_states, risk_evaluations. Phase 5 (PLAN sections 61, 64, 93) :
orders, positions.

Les autres tables metier (setups, decisions, positions, risk_evaluations,
orders, fills, post_trade_reports, lessons...) listees en MASTER section 16
arrivent avec les moteurs correspondants, phase par phase.

Les colonnes enumerees sont typees `String` cote base et validees par les
enumerations Pydantic a la frontiere (contrats du domaine) : on evite les
types ENUM natifs PostgreSQL, couteux a faire evoluer en migration.
"""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from domain.enums import (
    DecisionType,
    EventSeverity,
    EventStatus,
    HealthState,
    LessonStatus,
    OrderSide,
    OrderStatus,
    OrderType,
    PositionState,
    RiskLockState,
    SetupState,
    StrategyArea,
    StrategyVersionStatus,
    Timeframe,
    TradeOutcome,
    WatchConditionType,
    ZoneStatus,
    ZoneType,
)
from infrastructure.db.base import Base, TimestampedTable


def _values_constraint(column: str, enum: type[StrEnum]) -> str:
    """Genere la clause SQL `col IN (...)` a partir d'une enumeration.

    La contrainte vit ainsi au plus pres de la definition metier : ajouter un
    etat sans migration devient une erreur visible.
    """
    values = ", ".join(f"'{member.value}'" for member in enum)
    return f"{column} IN ({values})"


class StrategyVersionRow(Base, TimestampedTable):
    """Version publiee d'un document de strategie.

    Le couple (area, version) est unique : deux jeux de regles differents ne
    peuvent pas porter le meme numero.
    """

    __tablename__ = "strategy_versions"

    area: Mapped[str] = mapped_column(String(20), nullable=False)
    strategy_version: Mapped[str] = mapped_column(String(20), nullable=False)
    document_path: Mapped[str] = mapped_column(String(512), nullable=False)
    document_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    effective_from: Mapped[datetime] = mapped_column(nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("area", "strategy_version", name="uq_strategy_versions_area_version"),
        CheckConstraint(_values_constraint("area", StrategyArea), name="area_allowed"),
        CheckConstraint(_values_constraint("status", StrategyVersionStatus), name="status_allowed"),
    )


class EventRow(Base, TimestampedTable):
    """Evenement persiste (Event Bus = table + outbox, PLAN section 88).

    `id` porte l'`event_id` de l'`EventEnvelope`.
    `deduplication_key` est unique : c'est la garantie d'idempotence, un
    evenement rejoue ne peut pas etre traite deux fois (MASTER section 30).
    """

    __tablename__ = "events"

    type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=EventStatus.PENDING)
    entity_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    pair: Mapped[str | None] = mapped_column(String(16), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(nullable=False)
    received_at: Mapped[datetime] = mapped_column(nullable=False)
    processed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    deduplication_key: Mapped[str] = mapped_column(String(255), nullable=False)
    correlation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    attempts: Mapped[int] = mapped_column(nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    __table_args__ = (
        UniqueConstraint("deduplication_key", name="uq_events_deduplication_key"),
        CheckConstraint(_values_constraint("severity", EventSeverity), name="severity_allowed"),
        CheckConstraint(_values_constraint("status", EventStatus), name="status_allowed"),
        Index("ix_events_status_occurred_at", "status", "occurred_at"),
        Index("ix_events_pair_occurred_at", "pair", "occurred_at"),
        Index("ix_events_correlation_id", "correlation_id"),
    )


class SystemHealthRow(Base, TimestampedTable):
    """Historique des controles de sante (MASTER section 25)."""

    __tablename__ = "system_health"

    service: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    trading_status: Mapped[str] = mapped_column(String(32), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(nullable=False)
    components: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    __table_args__ = (
        CheckConstraint(_values_constraint("state", HealthState), name="state_allowed"),
        Index("ix_system_health_service_observed_at", "service", "observed_at"),
    )


class AuditLogRow(Base, TimestampedTable):
    """Piste d'audit (MASTER section 25, FONCTIONNEMENT section 55).

    Toute action sensible y est tracee, qu'elle vienne d'Hermes, d'un job
    planifie ou d'un humain via le dashboard.
    """

    __tablename__ = "audit_log"

    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    correlation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    __table_args__ = (
        Index("ix_audit_log_occurred_at", "occurred_at"),
        Index("ix_audit_log_correlation_id", "correlation_id"),
        Index("ix_audit_log_entity_type_entity_id", "entity_type", "entity_id"),
    )


class CandleRow(Base, TimestampedTable):
    """Bougie OHLC persistee (PLAN section 22).

    Seules des bougies **cloturees** sont persistees : l'ingestion ecarte les
    bougies en formation (PLAN section 24), donc aucune colonne `is_closed`.

    `uq_market_candles_identity` porte la contrainte d'unicite du document :
    unique(pair, timeframe, open_time, source). L'ingestion s'appuie dessus
    (INSERT ... ON CONFLICT DO NOTHING) pour etre rejouable sans doublon.
    """

    __tablename__ = "market_candles"

    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(4), nullable=False)
    open_time: Mapped[datetime] = mapped_column(nullable=False)
    close_time: Mapped[datetime] = mapped_column(nullable=False)
    open: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    high: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    low: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    close: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    volume: Mapped[Decimal | None] = mapped_column(Numeric(20, 4), nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "pair", "timeframe", "open_time", "source", name="uq_market_candles_identity"
        ),
        CheckConstraint("close_time > open_time", name="time_order"),
        CheckConstraint(
            "low <= open AND low <= close AND high >= open AND high >= close AND low > 0",
            name="ohlc_coherent",
        ),
        CheckConstraint("volume IS NULL OR volume >= 0", name="volume_positive"),
        CheckConstraint(_values_constraint("timeframe", Timeframe), name="timeframe_allowed"),
        Index("ix_market_candles_series_close_time", "pair", "timeframe", "close_time"),
    )


class ZoneRow(Base, TimestampedTable):
    """Zone persistee (MASTER section 12).

    `id` porte le `zone_id` deterministe derive du niveau fondateur : une
    meme zone conserve son identifiant d'un calcul a l'autre, ce qui permet
    au Watcher (phase 9) de suivre une zone et au post-trade de reconstituer
    la carte telle qu'elle etait au moment de la decision.

    `computed_as_of` horodate la carte qui a produit cette version de la
    ligne : deux recalculs a des instants differents mettent a jour la meme
    ligne, jamais deux lignes concurrentes.
    """

    __tablename__ = "zones"

    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(4), nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    lower_bound: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    upper_bound: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    score: Mapped[int] = mapped_column(nullable=False)
    score_components: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    touch_count: Mapped[int] = mapped_column(nullable=False, default=0)
    reaction_count: Mapped[int] = mapped_column(nullable=False, default=0)
    max_reaction_atr: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    role_flipped: Mapped[bool] = mapped_column(nullable=False, default=False)
    level_count: Mapped[int] = mapped_column(nullable=False, default=1)
    origins: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    confluence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    first_seen_at: Mapped[datetime] = mapped_column(nullable=False)
    confirmed_at: Mapped[datetime] = mapped_column(nullable=False)
    last_touch_at: Mapped[datetime | None] = mapped_column(nullable=True)
    last_reaction_at: Mapped[datetime | None] = mapped_column(nullable=True)
    broken_at: Mapped[datetime | None] = mapped_column(nullable=True)
    flipped_at: Mapped[datetime | None] = mapped_column(nullable=True)
    computed_as_of: Mapped[datetime] = mapped_column(nullable=False)
    algorithm_version: Mapped[str] = mapped_column(String(20), nullable=False)
    engine_version: Mapped[str] = mapped_column(String(20), nullable=False)
    config_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        CheckConstraint("upper_bound > lower_bound", name="bounds_order"),
        CheckConstraint("lower_bound > 0", name="bounds_positive"),
        CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),
        CheckConstraint(_values_constraint("timeframe", Timeframe), name="timeframe_allowed"),
        CheckConstraint(_values_constraint("type", ZoneType), name="type_allowed"),
        CheckConstraint(_values_constraint("status", ZoneStatus), name="status_allowed"),
        Index("ix_zones_pair_timeframe_status", "pair", "timeframe", "status"),
        Index("ix_zones_pair_bounds", "pair", "lower_bound", "upper_bound"),
    )


class RiskStateRow(Base, TimestampedTable):
    """Etat journalier du Risk Engine (PLAN section 46).

    Une ligne par journee de trading (`business_date` unique) : la ligne de
    la veille reste en place et sert de snapshot (PLAN section 48). Les
    registres d'idempotence sont stockes en JSONB.
    """

    __tablename__ = "risk_states"

    business_date: Mapped[date] = mapped_column(nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    reference_equity: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    daily_risk_limit: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    daily_risk_reserved: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    daily_realized_loss: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    new_trades_today: Mapped[int] = mapped_column(nullable=False, default=0)
    closed_wins_today: Mapped[int] = mapped_column(nullable=False, default=0)
    closed_losses_today: Mapped[int] = mapped_column(nullable=False, default=0)
    open_positions: Mapped[int] = mapped_column(nullable=False, default=0)
    lock_state: Mapped[str] = mapped_column(String(32), nullable=False)
    lock_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reset_at: Mapped[datetime] = mapped_column(nullable=False)
    reservations: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    registered_trade_ids: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    open_position_ids: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    processed_closure_ids: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    kill_switch_engaged: Mapped[bool] = mapped_column(nullable=False, default=False)
    state_version: Mapped[int] = mapped_column(nullable=False, default=1)

    __table_args__ = (
        UniqueConstraint("business_date", name="uq_risk_states_business_date"),
        CheckConstraint(_values_constraint("lock_state", RiskLockState), name="lock_allowed"),
        CheckConstraint(
            "reference_equity > 0 AND daily_risk_limit >= 0 "
            "AND daily_risk_reserved >= 0 AND daily_realized_loss >= 0",
            name="amounts_positive",
        ),
    )


class RiskEvaluationRow(Base, TimestampedTable):
    """Evaluation persistee, approbation ou refus (sheet section 52)."""

    __tablename__ = "risk_evaluations"

    business_date: Mapped[date] = mapped_column(nullable=False)
    proposal_id: Mapped[UUID] = mapped_column(nullable=False)
    decision_id: Mapped[UUID | None] = mapped_column(nullable=True)
    correlation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    approved: Mapped[bool] = mapped_column(nullable=False)
    risk_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 3), nullable=True)
    risk_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    position_size: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    computed_rr: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    rejected_codes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    failed_rules: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    checks: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    lock_state_before: Mapped[str] = mapped_column(String(32), nullable=False)
    proposal: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    sizing: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    config_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    engine_version: Mapped[str] = mapped_column(String(20), nullable=False)

    __table_args__ = (
        UniqueConstraint("proposal_id", "created_at", name="uq_risk_evaluations_proposal_at"),
        Index("ix_risk_evaluations_business_date", "business_date"),
        Index("ix_risk_evaluations_pair_created_at", "pair", "created_at"),
        Index("ix_risk_evaluations_decision_id", "decision_id"),
    )


class OrderRow(Base, TimestampedTable):
    """Ordre envoye au broker (PLAN section 61).

    Trois contraintes d'unicite portent l'idempotence de bout en bout
    (PLAN section 64) :

    - `execution_request_id` : un rejeu ne cree jamais un second ordre ;
    - `client_order_id` : identifiant transmis au broker ;
    - `approval_id` : un jeton d'approbation ne finance qu'un seul ordre.
    """

    __tablename__ = "orders"

    execution_request_id: Mapped[UUID] = mapped_column(nullable=False)
    client_order_id: Mapped[str] = mapped_column(String(64), nullable=False)
    approval_id: Mapped[UUID] = mapped_column(nullable=False)
    decision_id: Mapped[UUID] = mapped_column(nullable=False)
    correlation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    order_type: Mapped[str] = mapped_column(String(16), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    filled_quantity: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False, default=0)
    requested_price: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    filled_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    stop: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    target: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    broker_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    broker_position_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reject_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    slippage: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    slippage_breach: Mapped[bool] = mapped_column(nullable=False, default=False)
    needs_reconciliation: Mapped[bool] = mapped_column(nullable=False, default=False)
    submitted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    filled_at: Mapped[datetime | None] = mapped_column(nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(nullable=True)

    __table_args__ = (
        UniqueConstraint("execution_request_id", name="uq_orders_execution_request_id"),
        UniqueConstraint("client_order_id", name="uq_orders_client_order_id"),
        UniqueConstraint("approval_id", name="uq_orders_approval_id"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint(_values_constraint("status", OrderStatus), name="status_allowed"),
        CheckConstraint(_values_constraint("side", OrderSide), name="side_allowed"),
        CheckConstraint(_values_constraint("order_type", OrderType), name="type_allowed"),
        Index("ix_orders_decision_id", "decision_id"),
        Index("ix_orders_status_created_at", "status", "created_at"),
        Index("ix_orders_needs_reconciliation", "needs_reconciliation"),
    )


class PositionRow(Base, TimestampedTable):
    """Position suivie localement (PLAN section 93).

    La verite reste le broker : cette table est reconciliee periodiquement
    et au demarrage (PLAN sections 65 et 123).
    """

    __tablename__ = "positions"

    correlation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    decision_id: Mapped[UUID | None] = mapped_column(nullable=True)
    setup_id: Mapped[UUID | None] = mapped_column(nullable=True)
    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    requested_entry: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    filled_entry: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    stop: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    target: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    broker_position_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    client_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    opened_at: Mapped[datetime | None] = mapped_column(nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    realized_pnl: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    slippage: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)

    __table_args__ = (
        UniqueConstraint("broker_position_id", name="uq_positions_broker_position_id"),
        CheckConstraint("quantity >= 0", name="quantity_positive"),
        CheckConstraint(_values_constraint("state", PositionState), name="state_allowed"),
        Index("ix_positions_state_opened_at", "state", "opened_at"),
        Index("ix_positions_decision_id", "decision_id"),
    )


class PositionSnapshotRow(Base, TimestampedTable):
    """Instantane d'une position ouverte (PLAN section 94).

    Table **append-only** : un instantane n'est jamais corrige, un nouveau est
    pris. C'est ce qui rend le chemin de prix reconstructible et opposable en
    post-trade (PLAN sections 100-101).
    """

    __tablename__ = "position_snapshots"

    position_id: Mapped[str] = mapped_column(String(64), nullable=False)
    correlation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    at: Mapped[datetime] = mapped_column(nullable=False)
    mark: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    mark_time: Mapped[datetime] = mapped_column(nullable=False)
    entry: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    stop: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    target: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 4), nullable=False)
    unrealized_pnl: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    pnl_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    stop_distance: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    target_distance: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    r_multiple: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)

    __table_args__ = (
        CheckConstraint("quantity >= 0", name="quantity_positive"),
        Index("ix_position_snapshots_position_at", "position_id", "at"),
    )


class TradeFeaturesRow(Base, TimestampedTable):
    """Vecteur structure d'un trade clos (PLAN section 105).

    Indexe par des colonnes reelles, pas par un JSON : la recherche est faite
    par filtres SQL exacts (PLAN section 106), pas par similarite semantique
    (MASTER section 47).
    """

    __tablename__ = "trade_features"

    position_id: Mapped[str] = mapped_column(String(64), nullable=False)
    correlation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    closed_at: Mapped[datetime] = mapped_column(nullable=False)
    fundamental_regime: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fundamental_score: Mapped[int | None] = mapped_column(nullable=True)
    technical_regime: Mapped[str | None] = mapped_column(String(16), nullable=True)
    setup_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    atr_percentile: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    volatility_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    planned_rr: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    nearest_obstacle_atr: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    session: Mapped[str | None] = mapped_column(String(16), nullable=True)
    macro_proximity_minutes: Mapped[int | None] = mapped_column(nullable=True)
    outcome: Mapped[str] = mapped_column(String(8), nullable=False)
    realized_r: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    decision_quality: Mapped[int | None] = mapped_column(nullable=True)
    timeframes: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    __table_args__ = (
        UniqueConstraint("position_id", name="uq_trade_features_position_id"),
        CheckConstraint(_values_constraint("outcome", TradeOutcome), name="outcome_allowed"),
        Index("ix_trade_features_search", "pair", "direction", "setup_type"),
        Index("ix_trade_features_regime", "technical_regime", "volatility_state"),
    )


class LessonRow(Base, TimestampedTable):
    """Lecon en cours de vie (MASTER section 18, PLAN sections 109-115).

    `status` ne change jamais tout seul : chaque transition passe par le
    pipeline de validation. Aucune modification de production n'en decoule.
    """

    __tablename__ = "lessons"

    status: Mapped[str] = mapped_column(String(16), nullable=False)
    strategy_area: Mapped[str] = mapped_column(String(16), nullable=False)
    pattern: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(nullable=False, default=0.0)
    correlation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        CheckConstraint(_values_constraint("status", LessonStatus), name="status_allowed"),
        CheckConstraint(_values_constraint("strategy_area", StrategyArea), name="area_allowed"),
        Index("ix_lessons_status", "status"),
    )


class StrategyProposalRow(Base, TimestampedTable):
    """Proposition de nouvelle version de strategie (PLAN section 115).

    `approved` est `False` a la creation et ne passe a `True` que par une
    action humaine explicite : c'est l'invariant 9 rendu structurel.
    """

    __tablename__ = "strategy_proposals"

    lesson_id: Mapped[str] = mapped_column(String(64), nullable=False)
    strategy_area: Mapped[str] = mapped_column(String(16), nullable=False)
    current_version: Mapped[str] = mapped_column(String(20), nullable=False)
    proposed_version: Mapped[str] = mapped_column(String(20), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_count: Mapped[int] = mapped_column(nullable=False, default=0)
    demonstrated_effect: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    approved: Mapped[bool] = mapped_column(nullable=False, default=False)
    approved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "lesson_id", "proposed_version", name="uq_strategy_proposals_lesson_version"
        ),
        CheckConstraint(_values_constraint("strategy_area", StrategyArea), name="area_allowed"),
    )


class TradeClosureSnapshotRow(Base, TimestampedTable):
    """Dossier fige a la cloture (PLAN section 99).

    `unique(position_id)` : une position n'a qu'un figeage. Le reecrire
    reviendrait a figer deux etats differents — la piece perdrait sa valeur.
    """

    __tablename__ = "trade_closure_snapshots"

    position_id: Mapped[str] = mapped_column(String(64), nullable=False)
    correlation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    outcome: Mapped[str] = mapped_column(String(8), nullable=False)
    opened_at: Mapped[datetime] = mapped_column(nullable=False)
    closed_at: Mapped[datetime] = mapped_column(nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("position_id", name="uq_trade_closure_snapshots_position_id"),
        CheckConstraint(_values_constraint("outcome", TradeOutcome), name="outcome_allowed"),
    )


class PostTradeReportRow(Base, TimestampedTable):
    """Rapport post-trade et son rendu lisible (PLAN sections 103-104)."""

    __tablename__ = "post_trade_reports"

    position_id: Mapped[str] = mapped_column(String(64), nullable=False)
    setup_id: Mapped[UUID | None] = mapped_column(nullable=True)
    decision_id: Mapped[UUID | None] = mapped_column(nullable=True)
    correlation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    outcome: Mapped[str] = mapped_column(String(8), nullable=False)
    decision_quality: Mapped[int] = mapped_column(nullable=False)
    fundamental: Mapped[str] = mapped_column(String(16), nullable=False)
    technical: Mapped[str] = mapped_column(String(16), nullable=False)
    entry_timing: Mapped[str] = mapped_column(String(16), nullable=False)
    stop_quality: Mapped[str] = mapped_column(String(16), nullable=False)
    target_quality: Mapped[str] = mapped_column(String(20), nullable=False)
    sizing_quality: Mapped[str] = mapped_column(String(16), nullable=False)
    execution_quality: Mapped[str] = mapped_column(String(16), nullable=False)
    mae: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    mfe: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    time_in_trade_seconds: Mapped[int | None] = mapped_column(nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    markdown: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        UniqueConstraint("position_id", name="uq_post_trade_reports_position_id"),
        CheckConstraint(_values_constraint("outcome", TradeOutcome), name="outcome_allowed"),
        CheckConstraint("decision_quality BETWEEN 0 AND 100", name="decision_quality_bounded"),
        Index("ix_post_trade_reports_outcome", "outcome"),
    )


class DecisionRow(Base, TimestampedTable):
    """Decision d'Hermes, persistee avant toute action (PLAN section 79).

    `id` porte le `decision_id` : le rejeu d'une meme decision est refuse par
    la cle primaire — l'idempotence est une garantie de la base
    (MASTER section 30).
    """

    __tablename__ = "decisions"

    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    pair: Mapped[str | None] = mapped_column(String(16), nullable=True)
    direction: Mapped[str | None] = mapped_column(String(8), nullable=True)
    setup_id: Mapped[UUID | None] = mapped_column(nullable=True)
    position_id: Mapped[UUID | None] = mapped_column(nullable=True)
    correlation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    entry: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    stop: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    target: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    quality_score: Mapped[int | None] = mapped_column(nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Decision complete au format du contrat (source de verite d'audit).
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    #: Issue du pipeline : EXECUTED, RISK_REJECTED, WATCHING, RECORDED,
    #: REFUSED... — renseignee apres traitement, jamais avant persistance.
    outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    outcome_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_at: Mapped[datetime] = mapped_column(nullable=False)

    __table_args__ = (
        CheckConstraint(_values_constraint("decision", DecisionType), name="decision_allowed"),
        Index("ix_decisions_pair_decided_at", "pair", "decided_at"),
        Index("ix_decisions_setup_id", "setup_id"),
    )


class SetupRow(Base, TimestampedTable):
    """Setup suivi de sa detection a son analyse post-trade (MASTER section 31)."""

    __tablename__ = "setups"

    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    correlation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    fundamental_thesis_id: Mapped[UUID | None] = mapped_column(nullable=True)
    technical_setup_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    stop: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    target: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    rr: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    strategy_fundamental: Mapped[str] = mapped_column(String(20), nullable=False)
    strategy_technical: Mapped[str] = mapped_column(String(20), nullable=False)
    strategy_risk: Mapped[str] = mapped_column(String(20), nullable=False)
    invalidation_conditions: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    expires_at: Mapped[datetime | None] = mapped_column(nullable=True)

    __table_args__ = (
        CheckConstraint(_values_constraint("state", SetupState), name="state_allowed"),
        Index("ix_setups_pair_state", "pair", "state"),
    )


class WatchConditionRow(Base, TimestampedTable):
    """Condition de surveillance confiee au Watcher (PLAN section 90).

    C'est l'objet qui permet a Hermes de dormir : WAIT est un etat actif
    (FONCTIONNEMENT section 52).
    """

    __tablename__ = "watch_conditions"

    setup_id: Mapped[UUID | None] = mapped_column(nullable=True)
    decision_id: Mapped[UUID | None] = mapped_column(nullable=True)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    pair: Mapped[str | None] = mapped_column(String(16), nullable=True)
    condition_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    expires_at: Mapped[datetime | None] = mapped_column(nullable=True)
    last_evaluated_at: Mapped[datetime | None] = mapped_column(nullable=True)
    active: Mapped[bool] = mapped_column(nullable=False, default=True)

    __table_args__ = (
        CheckConstraint(_values_constraint("type", WatchConditionType), name="type_allowed"),
        Index("ix_watch_conditions_active_pair", "active", "pair"),
        Index("ix_watch_conditions_setup_id", "setup_id"),
    )
