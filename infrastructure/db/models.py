"""Tables persistees.

Phase 1 (PLAN section 15) : strategy_versions, events, system_health,
audit_log. Phase 2 (PLAN section 22) : market_candles. Phase 3 (MASTER
section 12) : zones. Phase 4 (PLAN sections 46, 58 ; sheet section 52) :
risk_states, risk_evaluations. Phase 5 (PLAN sections 61, 64, 93) :
orders, positions. Enrichissement day trading (plan section 4.2) : journee
logique, Morning Brief, carte intraday, post-news, operations de routine et
statistiques segmentees.

Les autres tables metier (setups, decisions, positions, risk_evaluations,
orders, fills, post_trade_reports, lessons...) listees en MASTER section 16
arrivent avec les moteurs correspondants, phase par phase.

Les tables de l'enrichissement portent, en plus de leurs colonnes indexees,
une colonne `payload` qui contient le contrat complet serialise. Les colonnes
servent a chercher et a contraindre ; `payload` sert a **relire l'objet tel
qu'il a ete ecrit**, sans reconstruction champ par champ — c'est ce qui rend
une journee rejouable des mois plus tard sans dependre de la forme courante
des modeles (motif deja retenu pour `decisions` et `post_trade_reports`).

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
from sqlalchemy.schema import SchemaItem

from domain.enums import (
    DataQualityStatus,
    DecisionType,
    Direction,
    DriverType,
    EventSeverity,
    EventStatus,
    EventTier,
    FlatOutcome,
    FundamentalBias,
    HealthState,
    IntradayLevelType,
    LessonStatus,
    LiquidityTier,
    NoTradeReason,
    OrderSide,
    OrderStatus,
    OrderType,
    PositionState,
    PostNewsState,
    RegulatorState,
    RiskLockState,
    RoutineState,
    SetupState,
    StrategyArea,
    StrategyVersionStatus,
    Timeframe,
    TradeOutcome,
    TradingDayStatus,
    TradingPhase,
    TradingSession,
    VetoStrength,
    WatchConditionType,
    WatchlistEntryStatus,
    ZoneStatus,
    ZoneType,
)
from domain.models import MAX_WATCHLIST_SIZE, MIN_WATCHLIST_SIZE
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

    # Contexte day trading (plan enrichissement section 16.2). Des colonnes
    # reelles, comme le reste de la table : ces champs sont des **cles de
    # segmentation** — `by_weekday` filtre sur `day_of_week`, la revue
    # hebdomadaire sur la phase et la fenetre — et un JSON ne se filtre pas en
    # SQL exact. Ils ont d'abord existe dans le modele sans exister ici : la
    # segmentation par jour de semaine retombait donc en silence sur `UNKNOWN`,
    # puisque chaque trade relu avait `day_of_week = None`.
    trading_day_id: Mapped[UUID | None] = mapped_column(nullable=True)
    trading_phase: Mapped[str | None] = mapped_column(String(24), nullable=True)
    day_of_week: Mapped[int | None] = mapped_column(nullable=True)
    driver_of_day: Mapped[str | None] = mapped_column(String(32), nullable=True)
    watchlist_rank: Mapped[int | None] = mapped_column(nullable=True)
    entry_window: Mapped[str | None] = mapped_column(String(16), nullable=True)
    time_to_flat: Mapped[int | None] = mapped_column(nullable=True)
    blackout_distance: Mapped[int | None] = mapped_column(nullable=True)
    vwap_context: Mapped[str | None] = mapped_column(String(24), nullable=True)
    pdh_pdl_context: Mapped[str | None] = mapped_column(String(24), nullable=True)
    asia_range_context: Mapped[str | None] = mapped_column(String(24), nullable=True)
    post_news_context: Mapped[str | None] = mapped_column(String(32), nullable=True)
    time_stop_result: Mapped[str | None] = mapped_column(String(24), nullable=True)

    __table_args__ = (
        UniqueConstraint("position_id", name="uq_trade_features_position_id"),
        CheckConstraint(_values_constraint("outcome", TradeOutcome), name="outcome_allowed"),
        Index("ix_trade_features_search", "pair", "direction", "setup_type"),
        Index("ix_trade_features_regime", "technical_regime", "volatility_state"),
        Index("ix_trade_features_daytrading", "day_of_week", "trading_phase", "entry_window"),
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


# ---------------------------------------------------------------------------
# Journee de trading et routine (plan enrichissement sections 4.3 et 12.2)
# ---------------------------------------------------------------------------


class TradingDayRow(Base, TimestampedTable):
    """Journee logique 23h00 -> 22h59:59 Paris (plan section 4.3).

    `unique(trading_date)` : la journee est l'unite de compte du risque, des
    statistiques et du journal. Deux lignes pour la meme date rendraient tous
    ces compteurs ambigus, sans qu'aucun ne se plaigne.
    """

    __tablename__ = "trading_days"

    trading_date: Mapped[date] = mapped_column(nullable=False)
    starts_at_utc: Mapped[datetime] = mapped_column(nullable=False)
    ends_at_utc: Mapped[datetime] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    routine_version: Mapped[str] = mapped_column(String(20), nullable=False)
    risk_state_id: Mapped[UUID | None] = mapped_column(nullable=True)
    brief_id: Mapped[UUID | None] = mapped_column(nullable=True)
    blocked_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("trading_date", name="uq_trading_days_trading_date"),
        CheckConstraint(_values_constraint("status", TradingDayStatus), name="status_allowed"),
        CheckConstraint("ends_at_utc > starts_at_utc", name="bounds_order"),
        Index("ix_trading_days_status", "status"),
    )


class DailyRoutineRow(Base, TimestampedTable):
    """Avancement de la machine de routine (plan section 12.2).

    `unique(trading_day_id)` : la journee n'a qu'une machine, qui avance. Une
    seconde ligne serait un second recit de la meme journee.

    `state` et `phase` cohabitent volontairement : la phase est une lecture de
    l'horloge, l'etat est ce que la journee a reellement fait. Leur ecart est
    l'anomalie que la table doit rendre visible.
    """

    __tablename__ = "daily_routines"

    trading_day_id: Mapped[UUID] = mapped_column(nullable=False)
    trading_date: Mapped[date] = mapped_column(nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    phase: Mapped[str] = mapped_column(String(24), nullable=False)
    entered_at: Mapped[datetime] = mapped_column(nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("trading_day_id", name="uq_daily_routines_trading_day_id"),
        CheckConstraint(_values_constraint("state", RoutineState), name="state_allowed"),
        CheckConstraint(_values_constraint("phase", TradingPhase), name="phase_allowed"),
        Index("ix_daily_routines_trading_date", "trading_date"),
    )


# ---------------------------------------------------------------------------
# Morning Brief et ses entrees (plan enrichissement sections 4.4 a 4.7)
# ---------------------------------------------------------------------------


class AsiaSessionSummaryRow(Base, TimestampedTable):
    """Recap de la sentinelle asiatique (plan section 7.3)."""

    __tablename__ = "asia_session_summaries"

    trading_day_id: Mapped[UUID] = mapped_column(nullable=False)
    trading_date: Mapped[date] = mapped_column(nullable=False)
    observed_from: Mapped[datetime] = mapped_column(nullable=False)
    observed_to: Mapped[datetime] = mapped_column(nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("trading_day_id", name="uq_asia_session_summaries_trading_day_id"),
        CheckConstraint("observed_to > observed_from", name="bounds_order"),
        Index("ix_asia_session_summaries_trading_date", "trading_date"),
    )


class MorningBriefRow(Base, TimestampedTable):
    """Le rituel de 07h00 (plan section 4.4).

    `unique(trading_day_id)` : le brief est le contexte obligatoire de la
    journee, et une decision doit pouvoir citer *le* brief, pas un parmi
    plusieurs. La validation d'Hermes met a jour la meme ligne.
    """

    __tablename__ = "morning_briefs"

    trading_day_id: Mapped[UUID] = mapped_column(nullable=False)
    trading_date: Mapped[date] = mapped_column(nullable=False)
    asia_summary_id: Mapped[UUID | None] = mapped_column(nullable=True)
    driver_of_day_id: Mapped[UUID | None] = mapped_column(nullable=True)
    watchlist_id: Mapped[UUID | None] = mapped_column(nullable=True)
    generated_at: Mapped[datetime] = mapped_column(nullable=False)
    validated_by_hermes_at: Mapped[datetime | None] = mapped_column(nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("trading_day_id", name="uq_morning_briefs_trading_day_id"),
        Index("ix_morning_briefs_trading_date", "trading_date"),
    )


class DriverOfDayRow(Base, TimestampedTable):
    """Driver du jour retenu par Hermes (plan section 4.5).

    `unique(trading_day_id, valid_from)` : un driver revise apres une
    publication majeure est une **nouvelle** ligne, pas une correction de la
    precedente. La trace montre alors que le recit du marche a change en
    cours de journee, et quand.
    """

    __tablename__ = "drivers_of_day"

    trading_day_id: Mapped[UUID] = mapped_column(nullable=False)
    trading_date: Mapped[date] = mapped_column(nullable=False)
    driver_type: Mapped[str] = mapped_column(String(24), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    valid_from: Mapped[datetime] = mapped_column(nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "trading_day_id", "valid_from", name="uq_drivers_of_day_trading_day_id_valid_from"
        ),
        CheckConstraint(_values_constraint("driver_type", DriverType), name="driver_type_allowed"),
        CheckConstraint("confidence BETWEEN 0 AND 1", name="confidence_range"),
        Index("ix_drivers_of_day_trading_date", "trading_date"),
    )


class CurrencyIntradayScoreRow(Base, TimestampedTable):
    """Scores intraday d'une devise (plan sections 6.3 a 6.5).

    Les scores bruts et leurs valeurs decrues cohabitent en colonnes : la
    decroissance n'ecrase jamais la mesure d'origine, sinon `apply_decay`
    cesserait d'etre rejouable.
    """

    __tablename__ = "currency_intraday_scores"

    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(nullable=False)
    event_score: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    tactical_score: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    event_score_delta: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    tactical_score_delta: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    decayed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    event_score_decayed: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    tactical_score_decayed: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    data_quality: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "currency", "computed_at", name="uq_currency_intraday_scores_currency_computed_at"
        ),
        CheckConstraint(
            _values_constraint("data_quality", DataQualityStatus), name="data_quality_allowed"
        ),
        Index("ix_currency_intraday_scores_currency_computed_at", "currency", "computed_at"),
    )


class BackgroundBiasRow(Base, TimestampedTable):
    """Biais de fond hebdomadaire (plan section 6.3).

    Ecrit par la revue du vendredi et par elle seule : `unique(currency,
    updated_at)` fait qu'une revue rejouee ne cree pas un second veto.
    """

    __tablename__ = "background_biases"

    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    veto: Mapped[str] = mapped_column(String(8), nullable=False)
    updated_at_utc: Mapped[datetime] = mapped_column(nullable=False)
    valid_until: Mapped[datetime] = mapped_column(nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "currency", "updated_at_utc", name="uq_background_biases_currency_updated_at_utc"
        ),
        CheckConstraint(_values_constraint("direction", FundamentalBias), name="direction_allowed"),
        CheckConstraint(_values_constraint("veto", VetoStrength), name="veto_allowed"),
        CheckConstraint("valid_until > updated_at_utc", name="validity_order"),
        Index("ix_background_biases_currency_valid_until", "currency", "valid_until"),
    )


class DailyWatchlistRow(Base, TimestampedTable):
    """Watchlist verrouillee du jour (plan sections 4.6 et 7.6).

    `unique(trading_day_id)` : une watchlist qu'on peut doubler a midi n'est
    plus une watchlist. Le verrou metier (`locked_at`) est complete ici par un
    verrou structurel — la journee n'a qu'une liste.
    """

    __tablename__ = "daily_watchlists"

    trading_day_id: Mapped[UUID] = mapped_column(nullable=False)
    trading_date: Mapped[date] = mapped_column(nullable=False)
    entry_count: Mapped[int] = mapped_column(nullable=False)
    locked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    change_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("trading_day_id", name="uq_daily_watchlists_trading_day_id"),
        CheckConstraint(
            f"entry_count BETWEEN {MIN_WATCHLIST_SIZE} AND {MAX_WATCHLIST_SIZE}",
            name="entry_count_range",
        ),
        CheckConstraint("changed_at IS NULL OR change_reason IS NOT NULL", name="change_justified"),
        Index("ix_daily_watchlists_trading_date", "trading_date"),
    )


class WatchlistEntryRow(Base, TimestampedTable):
    """Une paire retenue pour la journee (plan section 4.6).

    Table fille de `daily_watchlists`, indexee pour repondre sans ouvrir le
    JSON a « cette paire etait-elle surveillee ce jour-la ? » — question posee
    par le Risk Engine a chaque entree posterieure a 08h00.

    L'identite est `(trading_day_id, pair)` et non `(watchlist_id, pair)` :
    elle survit a une reecriture de la watchlist, donc le statut d'une entree
    n'est jamais duplique.
    """

    __tablename__ = "watchlist_entries"

    watchlist_id: Mapped[UUID] = mapped_column(nullable=False)
    trading_day_id: Mapped[UUID] = mapped_column(nullable=False)
    trading_date: Mapped[date] = mapped_column(nullable=False)
    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    rank: Mapped[int] = mapped_column(nullable=False)
    liquidity_tier: Mapped[str] = mapped_column(String(8), nullable=False)
    driver_alignment: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    conditional_plan_id: Mapped[UUID | None] = mapped_column(nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    allowed_sessions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("trading_day_id", "pair", name="uq_watchlist_entries_trading_day_id_pair"),
        CheckConstraint(
            _values_constraint("liquidity_tier", LiquidityTier), name="liquidity_tier_allowed"
        ),
        CheckConstraint(_values_constraint("status", WatchlistEntryStatus), name="status_allowed"),
        CheckConstraint(f"rank BETWEEN 1 AND {MAX_WATCHLIST_SIZE}", name="rank_range"),
        Index("ix_watchlist_entries_watchlist_id", "watchlist_id"),
        Index("ix_watchlist_entries_trading_date_pair", "trading_date", "pair"),
    )


class ConditionalPlanRow(Base, TimestampedTable):
    """Plan « si X alors Y » prepare le matin (plan section 4.7).

    `unique(trading_day_id, pair, valid_from)` : rejouer la construction du
    plan met a jour le meme plan ; un plan reecrit apres invalidation porte un
    autre debut de validite, donc une autre ligne.
    """

    __tablename__ = "conditional_plans"

    trading_day_id: Mapped[UUID] = mapped_column(nullable=False)
    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    valid_from: Mapped[datetime] = mapped_column(nullable=False)
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "trading_day_id",
            "pair",
            "valid_from",
            name="uq_conditional_plans_trading_day_id_pair_valid_from",
        ),
        CheckConstraint("expires_at > valid_from", name="validity_order"),
        Index("ix_conditional_plans_pair_valid_from", "pair", "valid_from"),
    )


# ---------------------------------------------------------------------------
# Carte intraday et protocole post-news (plan sections 9 et 10)
# ---------------------------------------------------------------------------


class IntradayLevelRow(Base, TimestampedTable):
    """Un niveau de la carte du jour (plan sections 9.1 a 9.5).

    L'identite metier est `(pair, valid_for, type)` : il n'y a qu'un PDH par
    paire et par journee. Recalculer la carte rafraichit la ligne existante au
    lieu d'en empiler une seconde ; le cycle de vie (`touched_at`,
    `broken_at`) est celui du niveau recalcule, c'est donc a l'appelant de le
    reporter d'une carte a la suivante.
    """

    __tablename__ = "intraday_levels"

    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    type: Mapped[str] = mapped_column(String(24), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    valid_for: Mapped[date] = mapped_column(nullable=False)
    source_timeframe: Mapped[str | None] = mapped_column(String(4), nullable=True)
    score: Mapped[int | None] = mapped_column(nullable=True)
    zone_id: Mapped[UUID | None] = mapped_column(nullable=True)
    computed_at: Mapped[datetime] = mapped_column(nullable=False)
    touched_at: Mapped[datetime | None] = mapped_column(nullable=True)
    broken_at: Mapped[datetime | None] = mapped_column(nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "pair", "valid_for", "type", name="uq_intraday_levels_pair_valid_for_type"
        ),
        CheckConstraint(_values_constraint("type", IntradayLevelType), name="type_allowed"),
        CheckConstraint(
            "source_timeframe IS NULL OR " + _values_constraint("source_timeframe", Timeframe),
            name="timeframe_allowed",
        ),
        CheckConstraint("price > 0", name="price_positive"),
        CheckConstraint("score IS NULL OR score BETWEEN 0 AND 100", name="score_range"),
        Index("ix_intraday_levels_valid_for_pair", "valid_for", "pair"),
    )


class SessionRangeRow(Base, TimestampedTable):
    """Range d'une session, range asiatique en tete (plan section 9.3).

    `finalized_at` porte la difference entre un range encore en construction
    et un range opposable : un breakout ne se juge que sur le second.
    """

    __tablename__ = "session_ranges"

    trading_day_id: Mapped[UUID] = mapped_column(nullable=False)
    trading_date: Mapped[date] = mapped_column(nullable=False)
    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    session: Mapped[str] = mapped_column(String(16), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(nullable=False)
    ends_at: Mapped[datetime] = mapped_column(nullable=False)
    high: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    low: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    range_size: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    range_size_atr: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    finalized_at: Mapped[datetime | None] = mapped_column(nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "trading_day_id",
            "pair",
            "session",
            name="uq_session_ranges_trading_day_id_pair_session",
        ),
        CheckConstraint(_values_constraint("session", TradingSession), name="session_allowed"),
        CheckConstraint("high >= low AND low > 0", name="bounds_order"),
        CheckConstraint("range_size >= 0", name="range_size_positive"),
        Index("ix_session_ranges_trading_date_pair", "trading_date", "pair"),
    )


class SessionVwapRow(Base, TimestampedTable):
    """VWAP de session et sa qualite de donnee (plan section 9.6).

    La contrainte `value IS NOT NULL` **si et seulement si** le statut vaut
    `FRESH` est celle du modele, recopiee ici : un VWAP calcule sur un volume
    absent ou synthetique serait un niveau que personne ne regarde, et la base
    ne doit pas pouvoir en contenir un.
    """

    __tablename__ = "session_vwap_snapshots"

    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    trading_date: Mapped[date] = mapped_column(nullable=False)
    value: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    samples: Mapped[int] = mapped_column(nullable=False, default=0)
    computed_at: Mapped[datetime] = mapped_column(nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "pair",
            "trading_date",
            "computed_at",
            name="uq_session_vwap_snapshots_pair_trading_date_computed_at",
        ),
        CheckConstraint(_values_constraint("status", DataQualityStatus), name="status_allowed"),
        CheckConstraint("(status = 'FRESH') = (value IS NOT NULL)", name="value_matches_status"),
        CheckConstraint("samples >= 0", name="samples_positive"),
        Index("ix_session_vwap_snapshots_pair_trading_date", "pair", "trading_date"),
    )


class EventBlackoutRow(Base, TimestampedTable):
    """Fenetre de silence d'une publication (plan sections 3.6 et 5.3).

    `scheduled_at_utc` est conserve a cote des bornes calculees : sans lui, une
    fenetre relue des mois plus tard ne dirait plus de quelle politique elle
    est issue, et la regle « les blackouts se calculent depuis
    `scheduled_at_utc` » deviendrait invalidable.
    """

    __tablename__ = "event_blackouts"

    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    tier: Mapped[str] = mapped_column(String(8), nullable=False)
    scheduled_at_utc: Mapped[datetime] = mapped_column(nullable=False)
    starts_at: Mapped[datetime] = mapped_column(nullable=False)
    ends_at: Mapped[datetime] = mapped_column(nullable=False)
    calendar_version: Mapped[str] = mapped_column(String(20), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "event_id", "currency", "category", name="uq_event_blackouts_event_id_currency_category"
        ),
        CheckConstraint(_values_constraint("tier", EventTier), name="tier_allowed"),
        CheckConstraint("ends_at > starts_at", name="bounds_order"),
        Index("ix_event_blackouts_window", "starts_at", "ends_at"),
        Index("ix_event_blackouts_currency_scheduled_at_utc", "currency", "scheduled_at_utc"),
    )


class MarketReactionRow(Base, TimestampedTable):
    """Lecture de la reaction du marche a une publication (plan section 10.5).

    Toutes les mesures sont nullables : `None` signifie « non mesurable », et
    la base ne doit pas pouvoir transformer cette absence en zero. C'est
    l'invariant central du projet, applique a la ligne.
    """

    __tablename__ = "market_reactions"

    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    direction_currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    direction_pair: Mapped[str | None] = mapped_column(String(8), nullable=True)
    two_year_yield_move_bp: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    amplitude: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    amplitude_atr: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    held: Mapped[bool | None] = mapped_column(nullable=True)
    retracement_pct: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    contradiction: Mapped[bool | None] = mapped_column(nullable=True)
    surprise_proxy: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    observed_from: Mapped[datetime] = mapped_column(nullable=False)
    observed_to: Mapped[datetime] = mapped_column(nullable=False)
    quality: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("event_id", "pair", name="uq_market_reactions_event_id_pair"),
        CheckConstraint(_values_constraint("quality", DataQualityStatus), name="quality_allowed"),
        CheckConstraint(
            "direction_currency IS NULL OR " + _values_constraint("direction_currency", Direction),
            name="direction_currency_allowed",
        ),
        CheckConstraint(
            "direction_pair IS NULL OR " + _values_constraint("direction_pair", Direction),
            name="direction_pair_allowed",
        ),
        CheckConstraint("observed_to > observed_from", name="bounds_order"),
        CheckConstraint(
            "two_year_yield_move_bp IS NOT NULL OR contradiction IS NULL",
            name="contradiction_needs_rates",
        ),
        Index("ix_market_reactions_pair_observed_from", "pair", "observed_from"),
    )


class PostNewsLevelRow(Base, TimestampedTable):
    """Niveaux laisses par la publication (plan section 10.6)."""

    __tablename__ = "post_news_levels"

    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    post_news_high: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    post_news_low: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    impulse_origin: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)
    first_retest_level: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)
    computed_at: Mapped[datetime] = mapped_column(nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("event_id", "pair", name="uq_post_news_levels_event_id_pair"),
        CheckConstraint(
            "post_news_high >= post_news_low AND post_news_low > 0", name="bounds_order"
        ),
        Index("ix_post_news_levels_pair_computed_at", "pair", "computed_at"),
    )


class PostNewsPlanRow(Base, TimestampedTable):
    """Plan post-news et son etat (plan sections 10.4 et 10.7).

    Le plan avance par mise a jour de la meme ligne : `unique(event_id, pair)`
    interdit deux plans concurrents pour la meme publication, donc deux droits
    d'executer pour un seul evenement.
    """

    __tablename__ = "post_news_plans"

    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    event_at: Mapped[datetime] = mapped_column(nullable=False)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    updated_driver: Mapped[str | None] = mapped_column(String(24), nullable=True)
    valid_until: Mapped[datetime] = mapped_column(nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("event_id", "pair", name="uq_post_news_plans_event_id_pair"),
        CheckConstraint(_values_constraint("state", PostNewsState), name="state_allowed"),
        CheckConstraint(
            "updated_driver IS NULL OR " + _values_constraint("updated_driver", DriverType),
            name="updated_driver_allowed",
        ),
        CheckConstraint("valid_until > event_at", name="validity_order"),
        Index("ix_post_news_plans_state_valid_until", "state", "valid_until"),
    )


# ---------------------------------------------------------------------------
# Operations de routine : time stop, flat, refus, revue du soir (section 14)
# ---------------------------------------------------------------------------


class TimeStopPolicyRow(Base, TimestampedTable):
    """Echeance d'une position intraday (plan section 14.1).

    `effective_deadline` est la propriete du modele, materialisee pour que la
    question « quelles positions arrivent a echeance ? » se reponde par un
    index et non par un balayage de toutes les lignes.
    """

    __tablename__ = "time_stop_policies"

    position_id: Mapped[UUID] = mapped_column(nullable=False)
    opened_at: Mapped[datetime] = mapped_column(nullable=False)
    setup_session: Mapped[str] = mapped_column(String(16), nullable=False)
    session_end_at: Mapped[datetime] = mapped_column(nullable=False)
    max_holding_deadline: Mapped[datetime] = mapped_column(nullable=False)
    mandatory_flat_deadline: Mapped[datetime] = mapped_column(nullable=False)
    effective_deadline: Mapped[datetime] = mapped_column(nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("position_id", name="uq_time_stop_policies_position_id"),
        CheckConstraint(
            _values_constraint("setup_session", TradingSession), name="setup_session_allowed"
        ),
        CheckConstraint(
            "effective_deadline <= mandatory_flat_deadline", name="flat_never_exceeded"
        ),
        Index("ix_time_stop_policies_effective_deadline", "effective_deadline"),
    )


class FlatOperationRow(Base, TimestampedTable):
    """Trace d'une operation de flat (plan section 14.3).

    `unique(trading_day_id, deadline)` : une echeance de flat produit une
    operation et une seule. Les nouvelles tentatives incrementent `attempts`
    sur la meme ligne, elles ne fabriquent pas un second recit du soir.
    """

    __tablename__ = "flat_operations"

    trading_day_id: Mapped[UUID] = mapped_column(nullable=False)
    trading_date: Mapped[date] = mapped_column(nullable=False)
    deadline: Mapped[datetime] = mapped_column(nullable=False)
    started_at: Mapped[datetime] = mapped_column(nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    positions_before: Mapped[int] = mapped_column(nullable=False)
    positions_after: Mapped[int] = mapped_column(nullable=False)
    orders_cancelled: Mapped[int] = mapped_column(nullable=False)
    attempts: Mapped[int] = mapped_column(nullable=False, default=1)
    kill_switch_engaged: Mapped[bool] = mapped_column(nullable=False, default=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "trading_day_id", "deadline", name="uq_flat_operations_trading_day_id_deadline"
        ),
        CheckConstraint(_values_constraint("outcome", FlatOutcome), name="outcome_allowed"),
        CheckConstraint(
            "positions_before >= 0 AND positions_after >= 0 "
            "AND orders_cancelled >= 0 AND attempts >= 1",
            name="counters_positive",
        ),
        Index("ix_flat_operations_trading_date", "trading_date"),
        Index("ix_flat_operations_outcome", "outcome"),
    )


class NoTradeDecisionRow(Base, TimestampedTable):
    """Refus journalise (plan section 4.9).

    Aucune contrainte d'unicite metier : plusieurs refus par paire et par jour
    sont legitimes, ils n'ont pas le meme motif ni le meme instant. C'est la
    cle primaire qui porte l'idempotence du rejeu.

    `reason_code` est indexe parce que la question posee chaque semaine est
    « qu'est-ce qui nous a le plus souvent arretes ? » — une phrase libre ne
    saurait pas y repondre.
    """

    __tablename__ = "no_trade_decisions"

    trading_day_id: Mapped[UUID] = mapped_column(nullable=False)
    trading_date: Mapped[date] = mapped_column(nullable=False)
    pair: Mapped[str] = mapped_column(String(16), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(32), nullable=False)
    trading_phase: Mapped[str] = mapped_column(String(24), nullable=False)
    decision_id: Mapped[UUID | None] = mapped_column(nullable=True)
    market_snapshot_id: Mapped[UUID | None] = mapped_column(nullable=True)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    counterfactual_tracking_enabled: Mapped[bool] = mapped_column(nullable=False, default=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        CheckConstraint(
            _values_constraint("reason_code", NoTradeReason), name="reason_code_allowed"
        ),
        CheckConstraint(
            _values_constraint("trading_phase", TradingPhase), name="trading_phase_allowed"
        ),
        Index("ix_no_trade_decisions_trading_date_pair", "trading_date", "pair"),
        Index("ix_no_trade_decisions_reason_code", "reason_code"),
        Index("ix_no_trade_decisions_trading_day_id", "trading_day_id"),
    )


class DailyPlanReviewRow(Base, TimestampedTable):
    """Comparaison du plan du matin et de la realite (plan section 16.3)."""

    __tablename__ = "daily_plan_reviews"

    trading_day_id: Mapped[UUID] = mapped_column(nullable=False)
    trading_date: Mapped[date] = mapped_column(nullable=False)
    planned_driver: Mapped[str] = mapped_column(String(24), nullable=False)
    observed_driver: Mapped[str] = mapped_column(String(24), nullable=False)
    brief_accuracy: Mapped[int] = mapped_column(nullable=False, default=0)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("trading_day_id", name="uq_daily_plan_reviews_trading_day_id"),
        CheckConstraint(
            _values_constraint("planned_driver", DriverType), name="planned_driver_allowed"
        ),
        CheckConstraint(
            _values_constraint("observed_driver", DriverType), name="observed_driver_allowed"
        ),
        CheckConstraint("brief_accuracy BETWEEN 0 AND 100", name="brief_accuracy_range"),
        Index("ix_daily_plan_reviews_trading_date", "trading_date"),
    )


# ---------------------------------------------------------------------------
# Statistiques segmentees, regulateur et revue hebdomadaire (section 17)
# ---------------------------------------------------------------------------


class _SegmentStatisticsColumns:
    """Colonnes communes aux quatre tables de statistiques segmentees.

    Le segment (session, paire, setup, jour de semaine) change ; la mesure,
    non. Quatre tables plutot qu'une colonne `dimension` : chacune est
    interrogee seule, et un segment mal range devient impossible.

    Toutes les mesures derivees sont nullables parce que `summarize` rend
    `None` sur un echantillon vide — jamais zero, qui se lirait « esperance
    nulle mesuree ».
    """

    segment: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Journee de reference du calcul, fournie par l'appelant : les statistiques
    #: elles-memes ne portent pas de date.
    computed_for: Mapped[date] = mapped_column(nullable=False)
    sample_size: Mapped[int] = mapped_column(nullable=False, default=0)
    expectancy_r: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    win_rate: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    total_r: Mapped[Decimal] = mapped_column(Numeric(14, 6), nullable=False)
    max_drawdown_r: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    confidence_low: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    confidence_high: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


def _segment_statistics_args(table: str) -> tuple[SchemaItem, ...]:
    """Contraintes communes aux tables de statistiques segmentees."""
    return (
        UniqueConstraint("segment", "computed_for", name=f"uq_{table}_segment_computed_for"),
        CheckConstraint("sample_size >= 0", name="sample_size_positive"),
        CheckConstraint(
            "win_rate IS NULL OR win_rate BETWEEN 0 AND 1",
            name="win_rate_range",
        ),
        Index(f"ix_{table}_computed_for", "computed_for"),
    )


class SessionStatisticsRow(Base, TimestampedTable, _SegmentStatisticsColumns):
    """Esperance par session (plan section 17.4)."""

    __tablename__ = "session_statistics"

    __table_args__ = _segment_statistics_args("session_statistics")


class PairStatisticsRow(Base, TimestampedTable, _SegmentStatisticsColumns):
    """Esperance par paire (plan section 17.4)."""

    __tablename__ = "pair_statistics"

    __table_args__ = _segment_statistics_args("pair_statistics")


class SetupStatisticsRow(Base, TimestampedTable, _SegmentStatisticsColumns):
    """Esperance par type de setup (plan section 17.4)."""

    __tablename__ = "setup_statistics"

    __table_args__ = _segment_statistics_args("setup_statistics")


class WeekdayStatisticsRow(Base, TimestampedTable, _SegmentStatisticsColumns):
    """Esperance par jour de semaine (plan section 17.4)."""

    __tablename__ = "weekday_statistics"

    __table_args__ = _segment_statistics_args("weekday_statistics")


class RiskRegulatorStateRow(Base, TimestampedTable):
    """Etat du regulateur statistique de risque (plan sections 11.6 et 17.3).

    `unique(trading_date)` : le regulateur a un etat par journee, comme le
    Risk Engine. Il ne touche qu'au multiplicateur — aucune colonne ici ne
    decrit une strategie, et c'est volontaire.
    """

    __tablename__ = "risk_regulator_states"

    trading_date: Mapped[date] = mapped_column(nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    multiplier: Mapped[Decimal] = mapped_column(Numeric(6, 4), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evaluated_at: Mapped[datetime] = mapped_column(nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("trading_date", name="uq_risk_regulator_states_trading_date"),
        CheckConstraint(_values_constraint("state", RegulatorState), name="state_allowed"),
        CheckConstraint("multiplier >= 0", name="multiplier_positive"),
    )


class WeeklyReviewRow(Base, TimestampedTable):
    """Revue du vendredi apres flat (plan section 17.5).

    `approved_by` reste nul tant qu'aucun humain n'a valide : une decision
    durable non validee est une proposition, exactement comme
    `StrategyProposal.approved` (invariant 9).
    """

    __tablename__ = "weekly_reviews"

    week_start: Mapped[date] = mapped_column(nullable=False)
    week_end: Mapped[date] = mapped_column(nullable=False)
    brier_score: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    quality_score_drift: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    __table_args__ = (
        UniqueConstraint("week_start", name="uq_weekly_reviews_week_start"),
        CheckConstraint("week_end >= week_start", name="bounds_order"),
        Index("ix_weekly_reviews_generated_at", "generated_at"),
    )


class CalibrationSnapshotRow(Base, TimestampedTable):
    """Mesure de calibration des confiances annoncees (plan section 6.13).

    `brier_score` est nul si et seulement si l'echantillon est vide, et la
    contrainte l'impose : zero est le score **parfait**, l'ecrire faute de
    donnees dirait exactement l'inverse de la realite.
    """

    __tablename__ = "calibration_snapshots"

    scope: Mapped[str] = mapped_column(String(64), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(nullable=False)
    sample_size: Mapped[int] = mapped_column(nullable=False, default=0)
    brier_score: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    mean_predicted: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    mean_observed: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    engine_version: Mapped[str] = mapped_column(String(20), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")

    __table_args__ = (
        UniqueConstraint("scope", "computed_at", name="uq_calibration_snapshots_scope_computed_at"),
        CheckConstraint("sample_size >= 0", name="sample_size_positive"),
        CheckConstraint("(sample_size = 0) = (brier_score IS NULL)", name="score_needs_sample"),
        CheckConstraint(
            "mean_predicted IS NULL OR mean_predicted BETWEEN 0 AND 1",
            name="mean_predicted_range",
        ),
        CheckConstraint(
            "mean_observed IS NULL OR mean_observed BETWEEN 0 AND 1", name="mean_observed_range"
        ),
        Index("ix_calibration_snapshots_computed_at", "computed_at"),
    )
