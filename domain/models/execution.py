"""Contrats de l'execution (PLAN sections 61-65 ; MASTER section 9).

Chaine imposee :

    Hermes decide -> persiste -> Risk Engine -> **jeton d'approbation signe**
    -> Execution Gateway -> Broker MCP -> broker

Le jeton est le pivot de securite : « une requete d'execution sans
`approval_token` valide doit etre refusee » (MASTER section 9). Il lie
l'autorisation a un `decision_id`, une paire, une direction, des contraintes
d'entree, un stop, un target, une taille maximale et une expiration.

`ExecutionRequest` et `Order` sont des interfaces critiques a stabiliser tot
(PLAN section 139).
"""

from decimal import Decimal
from typing import Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.clock import utc_now
from domain.enums import (
    CloseReason,
    Direction,
    DiscrepancyKind,
    ExecutionOutcome,
    OrderSide,
    OrderStatus,
    OrderType,
)
from domain.models.common import (
    SCHEMA_VERSION,
    CurrencyCode,
    DomainEntity,
    FiniteDecimal,
    Money,
    Pair,
    Price,
    SemVer,
    UtcDatetime,
)

_FROZEN = ConfigDict(extra="forbid", frozen=True)


class ApprovalToken(BaseModel):
    """Jeton d'approbation signe, emis par le Risk Engine (PLAN section 62).

    La `signature` est un HMAC-SHA256 sur l'ensemble des champs de liaison :
    Hermes ne peut ni forger un jeton, ni en modifier un seul champ. Le
    Gateway verifie signature, expiration, usage unique et concordance avec
    la requete.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    approval_id: UUID = Field(default_factory=uuid4)
    decision_id: UUID
    evaluation_id: UUID
    pair: Pair
    direction: Direction
    #: Taille maximale autorisee ; le Gateway refuse toute quantite superieure.
    max_quantity: FiniteDecimal = Field(gt=0)
    #: Contraintes d'entree : bande acceptable autour du prix approuve.
    entry_min: Price
    entry_max: Price
    stop: Price
    target: Price
    risk_pct: FiniteDecimal = Field(gt=0)
    issued_at: UtcDatetime
    expires_at: UtcDatetime
    signature: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _check_window(self) -> Self:
        if self.expires_at <= self.issued_at:
            msg = "jeton invalide : expires_at doit suivre issued_at"
            raise ValueError(msg)
        if self.entry_min.value > self.entry_max.value:
            msg = "jeton invalide : entry_min superieur a entry_max"
            raise ValueError(msg)
        return self

    def accepts_entry(self, price: Price) -> bool:
        return self.entry_min.value <= price.value <= self.entry_max.value


class ExecutionRequest(BaseModel):
    """Requete d'execution soumise au Gateway (PLAN section 63).

    `execution_request_id` est la cle d'idempotence : rejouer la meme requete
    ne cree jamais un second ordre (PLAN sections 30 et 64).
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: SemVer = SCHEMA_VERSION
    execution_request_id: UUID = Field(default_factory=uuid4)
    decision_id: UUID
    approval: ApprovalToken
    pair: Pair
    side: OrderSide
    order_type: OrderType = OrderType.MARKET
    quantity: FiniteDecimal = Field(gt=0)
    #: Prix demande ; obligatoire pour un LIMIT, indicatif pour un MARKET.
    requested_price: Price
    stop: Price
    target: Price
    correlation_id: UUID | None = None
    #: Confirmation humaine, exigee en mode DEMO_MANUAL_APPROVAL
    #: (FONCTIONNEMENT section 42).
    human_approved: bool = False


class Order(DomainEntity):
    """Ordre suivi localement (PLAN section 61).

    `client_order_id` est l'identifiant transmis au broker : unique, derive
    de `execution_request_id`, il rend l'operation idempotente jusque chez le
    broker (PLAN section 64).
    """

    execution_request_id: UUID
    client_order_id: str = Field(min_length=1, max_length=64)
    approval_id: UUID
    decision_id: UUID
    pair: Pair
    direction: Direction
    side: OrderSide
    order_type: OrderType
    quantity: FiniteDecimal = Field(gt=0)
    requested_price: Price
    filled_price: Price | None = None
    filled_quantity: FiniteDecimal = Field(default=Decimal(0), ge=0)
    stop: Price
    target: Price
    status: OrderStatus = OrderStatus.PENDING
    broker_order_id: str | None = None
    broker_position_id: str | None = None
    reject_reason: str | None = None
    #: Ecart entre prix demande et prix obtenu, signe defavorable positif.
    slippage: FiniteDecimal | None = None
    #: Fill hors de la bande d'entree approuvee (declencheur kill switch).
    slippage_breach: bool = False
    #: L'issue chez le broker est inconnue : ne jamais rejouer, reconcilier.
    needs_reconciliation: bool = False
    submitted_at: UtcDatetime | None = None
    filled_at: UtcDatetime | None = None
    closed_at: UtcDatetime | None = None


class ExecutionResult(BaseModel):
    """Reponse du Gateway a une requete d'execution."""

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    execution_request_id: UUID
    outcome: ExecutionOutcome
    accepted: bool
    reason: str = Field(min_length=1)
    rejected_codes: list[str] = Field(default_factory=list)
    failed_rules: list[str] = Field(default_factory=list)
    order: Order | None = None
    position_id: UUID | None = None
    gateway_version: SemVer


class ModificationRequest(BaseModel):
    """Demande de modification d'une position ouverte (PLAN section 97).

    Interdiction absolue d'eloigner le stop (RISK-014). Aucune augmentation
    de taille n'est possible : le pyramiding est interdit (RISK-013), donc
    aucun champ de quantite n'existe ici.
    """

    model_config = ConfigDict(extra="forbid")

    modification_id: UUID = Field(default_factory=uuid4)
    position_id: UUID
    new_stop: Price | None = None
    new_target: Price | None = None
    correlation_id: UUID | None = None

    @model_validator(mode="after")
    def _at_least_one_change(self) -> Self:
        if self.new_stop is None and self.new_target is None:
            msg = "modification vide : fournir new_stop et/ou new_target"
            raise ValueError(msg)
        return self


class CloseRequest(BaseModel):
    """Demande de cloture (PLAN section 98).

    `close_request_id` garantit l'absence de double cloture.
    """

    model_config = ConfigDict(extra="forbid")

    close_request_id: UUID = Field(default_factory=uuid4)
    position_id: UUID
    reason: CloseReason = CloseReason.STRATEGY_CLOSE
    correlation_id: UUID | None = None


class BrokerAccount(BaseModel):
    """Etat du compte tel que le broker le declare."""

    model_config = _FROZEN

    account_id: str = Field(min_length=1)
    currency: CurrencyCode
    balance: Money
    equity: Money
    open_position_count: int = Field(ge=0)


class BrokerPosition(BaseModel):
    """Position telle que le broker la declare (verite de reference)."""

    model_config = _FROZEN

    broker_position_id: str = Field(min_length=1)
    client_order_id: str | None = None
    pair: Pair
    direction: Direction
    quantity: FiniteDecimal = Field(gt=0)
    entry_price: Price
    stop: Price | None = None
    target: Price | None = None
    opened_at: UtcDatetime
    closed_at: UtcDatetime | None = None
    realized_pnl: Money | None = None
    close_reason: CloseReason | None = None

    @property
    def is_open(self) -> bool:
        return self.closed_at is None


class BrokerOrder(BaseModel):
    """Ordre tel que le broker le declare."""

    model_config = _FROZEN

    broker_order_id: str = Field(min_length=1)
    client_order_id: str = Field(min_length=1)
    pair: Pair
    side: OrderSide
    order_type: OrderType
    quantity: FiniteDecimal = Field(gt=0)
    requested_price: Price
    filled_price: Price | None = None
    status: OrderStatus
    broker_position_id: str | None = None
    reject_reason: str | None = None
    created_at: UtcDatetime
    filled_at: UtcDatetime | None = None


class BrokerOrderRequest(BaseModel):
    """Ordre soumis au broker par le Gateway (jamais par un autre composant)."""

    model_config = _FROZEN

    client_order_id: str = Field(min_length=1, max_length=64)
    pair: Pair
    side: OrderSide
    order_type: OrderType
    quantity: FiniteDecimal = Field(gt=0)
    requested_price: Price
    stop: Price
    target: Price


class PositionDiscrepancy(BaseModel):
    """Ecart local/broker constate a la reconciliation (PLAN section 65)."""

    model_config = _FROZEN

    kind: DiscrepancyKind
    pair: Pair | None = None
    position_id: UUID | None = None
    broker_position_id: str | None = None
    local_value: str | None = None
    broker_value: str | None = None
    detail: str = Field(min_length=1)


class ReconciliationReport(BaseModel):
    """Bilan d'une reconciliation.

    Toute incoherence est critique par defaut : « position not reconciled »
    figure parmi les conditions d'echec immediat (PLAN section 136) et
    « unknown exposure » parmi les declencheurs du kill switch (MASTER
    section 24).
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    checked_at: UtcDatetime = Field(default_factory=utc_now)
    local_open_positions: int = Field(ge=0)
    broker_open_positions: int = Field(ge=0)
    discrepancies: list[PositionDiscrepancy] = Field(default_factory=list)
    kill_switch_engaged: bool = False
    broker_reachable: bool = True
    gateway_version: SemVer

    @property
    def is_consistent(self) -> bool:
        return self.broker_reachable and not self.discrepancies


__all__ = [
    "ApprovalToken",
    "BrokerAccount",
    "BrokerOrder",
    "BrokerOrderRequest",
    "BrokerPosition",
    "CloseRequest",
    "ExecutionRequest",
    "ExecutionResult",
    "ModificationRequest",
    "Order",
    "PositionDiscrepancy",
    "ReconciliationReport",
]
