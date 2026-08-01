"""Contrats du Risk Engine (PLAN sections 46-58 ; sheet.md sections 48-51).

Points structurels imposes par le document de risk :

- `TradeProposal` ne possede **aucun champ de taille** : Hermes ne transmet
  jamais une taille librement choisie (sheet section 50). Le champ `rr` est
  declaratif et n'est jamais utilise : le moteur recalcule toujours le sien
  (PLAN section 51).
- `RiskEvaluation` embarque la proposition complete : chaque decision doit
  etre reconstructible a posteriori (sheet section 52).
"""

from datetime import date
from decimal import Decimal
from typing import Self
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import Direction, RiskLockState, VolatilityState
from domain.models.common import (
    CurrencyCode,
    DomainEntity,
    FiniteDecimal,
    Money,
    Pair,
    Price,
    Score,
    SemVer,
    StrategyVersionSet,
    UtcDatetime,
)
from domain.models.execution import ApprovalToken

_FROZEN = ConfigDict(extra="forbid", frozen=True)


class InstrumentMetadata(BaseModel):
    """Metadonnees de l'instrument necessaires au sizing (PLAN section 50).

    `quote_to_account_rate` : valeur d'une unite de devise de cotation en
    devise du compte (1 lorsque les deux coincident). Fournie par l'appelant
    tant que l'audit broker (phase 0) n'a pas branche une source de taux —
    conversion deterministe exigee par le plan.
    """

    model_config = _FROZEN

    pair: Pair
    pip_size: FiniteDecimal = Field(gt=0)
    #: Granularite de la taille (en unites de devise de base).
    unit_step: FiniteDecimal = Field(default=Decimal(1), gt=0)
    min_units: FiniteDecimal = Field(default=Decimal(1), gt=0)
    max_units: FiniteDecimal | None = Field(default=None, gt=0)
    quote_to_account_rate: FiniteDecimal = Field(gt=0)
    account_currency: CurrencyCode

    @model_validator(mode="after")
    def _check_bounds(self) -> Self:
        if self.max_units is not None and self.max_units < self.min_units:
            msg = "max_units ne peut pas etre inferieur a min_units"
            raise ValueError(msg)
        return self


class TradeProposal(BaseModel):
    """Proposition de trade soumise par Hermes (sheet section 50).

    Volontairement **sans taille, sans levier, sans pourcentage de risque** :
    le Risk Engine decide seul du niveau (0,5 / 0,75 / 1 %) et de la taille.
    La geometrie (stop/target du bon cote) n'est pas validee ici : le moteur
    la rejette avec un motif audite, plutot qu'une erreur de schema muette.
    """

    model_config = _FROZEN

    proposal_id: UUID = Field(default_factory=uuid4)
    decision_id: UUID | None = None
    correlation_id: UUID | None = None
    pair: Pair
    direction: Direction
    entry: Price
    stop: Price
    target: Price
    #: R/R declare par l'appelant — informatif uniquement, jamais utilise :
    #: le moteur recalcule le sien (PLAN section 51).
    rr: FiniteDecimal | None = None
    fundamental_score: Score | None = None
    technical_score: Score | None = None
    #: Score combine deja calcule ; a defaut, le moteur agrege les deux
    #: scores ci-dessus selon sa configuration.
    quality_score: Score | None = None
    volatility_state: VolatilityState | None = None
    #: Evenement macro critique imminent (CPI, NFP, banque centrale...).
    imminent_high_impact_event: bool = False
    #: Spread courant en unites de cotation ; None = information absente.
    spread: FiniteDecimal | None = Field(default=None, ge=0)
    strategy_versions: StrategyVersionSet
    market_snapshot_id: UUID | None = None
    #: Fraicheur des donnees d'analyse (PLAN section 157).
    data_as_of: UtcDatetime | None = None
    #: Peremption de la proposition (PLAN section 156).
    expires_at: UtcDatetime | None = None


class OpenPositionRisk(BaseModel):
    """Risque encore en jeu d'une position ouverte (sheet sections 27-29)."""

    model_config = _FROZEN

    position_id: str = Field(min_length=1)
    pair: Pair
    direction: Direction
    #: Risque jusqu'au stop, en % de l'equity de reference.
    risk_pct: FiniteDecimal = Field(ge=0)


class PortfolioContext(BaseModel):
    """Vue portefeuille fournie a l'evaluation (sheet sections 26-29).

    `open_positions` sert aussi de controle de coherence : un ecart avec
    l'etat du Risk Engine est une incoherence grave (sheet section 57).
    """

    model_config = _FROZEN

    open_positions: int = Field(ge=0)
    pending_orders: int = Field(default=0, ge=0)
    open_position_risks: list[OpenPositionRisk] = Field(default_factory=list)


class ModificationProposal(BaseModel):
    """Proposition de modification d'une position ouverte (PLAN section 97).

    Aucun champ de quantite : le pyramidage est interdit (RISK-013), donc la
    seule facon de « rajouter » serait un nouveau trade, qui repasserait par
    l'evaluation complete.
    """

    model_config = _FROZEN

    proposal_id: UUID = Field(default_factory=uuid4)
    decision_id: UUID | None = None
    position_id: UUID
    new_stop: Price | None = None
    new_target: Price | None = None
    reason: str | None = None
    correlation_id: UUID | None = None

    @model_validator(mode="after")
    def _at_least_one_change(self) -> "ModificationProposal":
        if self.new_stop is None and self.new_target is None:
            msg = "proposition vide : fournir new_stop et/ou new_target"
            raise ValueError(msg)
        return self


class CloseProposal(BaseModel):
    """Proposition de cloture (PLAN section 98).

    Le Risk Engine n'oppose pas de contrainte de budget a une cloture — elle
    reduit le risque — mais verifie que la position existe, que sa quantite
    est coherente et qu'aucune cloture n'est deja en cours.
    """

    model_config = _FROZEN

    proposal_id: UUID = Field(default_factory=uuid4)
    decision_id: UUID | None = None
    position_id: UUID
    reason: str | None = None
    correlation_id: UUID | None = None


class PositionVerdict(BaseModel):
    """Verdict du Risk Engine sur une modification ou une cloture."""

    model_config = _FROZEN

    proposal_id: UUID
    position_id: UUID
    approved: bool
    reason: str = Field(min_length=1)
    rejected_codes: list[str] = Field(default_factory=list)
    failed_rules: list[str] = Field(default_factory=list)
    engine_version: SemVer


class PositionSize(BaseModel):
    """Resultat du sizing (PLAN section 50, sheet section 10).

    `units` est calcule pour que le stop touche ~= risk_amount, marge de
    slippage comprise (sheet section 31), puis arrondi **vers le bas** au pas
    de l'instrument : le risque reel ne depasse jamais le budget.
    """

    model_config = _FROZEN

    units: FiniteDecimal = Field(ge=0)
    risk_pct: FiniteDecimal
    risk_amount: Money
    stop_distance: FiniteDecimal = Field(gt=0)
    #: Distance au stop majoree de la marge de slippage.
    effective_stop_distance: FiniteDecimal = Field(gt=0)
    #: Perte nominale si le stop est touche sans slippage (<= risk_amount).
    estimated_loss_at_stop: Money
    slippage_buffer_ratio: FiniteDecimal = Field(ge=0)
    algorithm_version: SemVer


class RiskEvaluation(DomainEntity):
    """Verdict du Risk Engine (sheet sections 51-52).

    Persistee **que la reponse soit APPROVED ou REJECTED** : chaque decision
    est journalisable et reconstructible. `reason` est le motif principal
    (premier echec dans l'ordre de priorite de sheet section 39) ; `checks`
    detaille chaque controle (None = non evaluable, ex. spread non fourni).
    """

    proposal: TradeProposal
    business_date: date | None = None
    approved: bool
    risk_pct: FiniteDecimal | None = None
    risk_amount: Money | None = None
    position_size: FiniteDecimal | None = None
    computed_rr: FiniteDecimal | None = None
    daily_risk_after_trade_pct: FiniteDecimal | None = None
    open_positions_after_trade: int | None = None
    reason: str = Field(min_length=1)
    #: Codes de tous les controles en echec, ordre de priorite sheet §39.
    rejected_codes: list[str] = Field(default_factory=list)
    #: IDs des regles metier violees (registre RISK-xxx).
    failed_rules: list[str] = Field(default_factory=list)
    checks: dict[str, bool | None] = Field(default_factory=dict)
    lock_state_before: RiskLockState
    sizing: PositionSize | None = None
    #: Jeton d'approbation signe, present **uniquement** si approuve.
    #: Seul l'Execution Gateway peut l'utiliser (MASTER section 9).
    approval: ApprovalToken | None = None
    config_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    engine_version: SemVer


__all__ = [
    "InstrumentMetadata",
    "OpenPositionRisk",
    "PortfolioContext",
    "PositionSize",
    "RiskEvaluation",
    "TradeProposal",
]
