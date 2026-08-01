"""Objets fondamentaux du domaine (MASTER section 36).

Phase 1 n'implemente que les **contrats de donnees** : aucune regle metier,
aucun seuil, aucun calcul. Les regles vivent dans les moteurs deterministes
des phases suivantes (Technical Engine, Zone Engine, Risk Engine) et dans les
documents de strategie qui en restent la source de verite.
"""

from datetime import date
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import (
    AnalysisQuality,
    DecisionType,
    Direction,
    EntryTimingQuality,
    ExecutionQuality,
    PositionState,
    RiskLockState,
    SetupState,
    SizingQuality,
    StopQuality,
    TargetQuality,
    TradeOutcome,
    TradingSession,
    TradingStatus,
    TriangulationVerdict,
    WatchConditionType,
)
from domain.models.common import (
    Confidence,
    CurrencyCode,
    DomainEntity,
    FiniteDecimal,
    Money,
    Pair,
    Price,
    Score,
    StrategyVersionSet,
    UtcDatetime,
)


class Setup(DomainEntity):
    """Opportunite suivie, de sa detection a son analyse post-trade.

    Machine a etats : MASTER section 31. Chaque transition est journalisee.
    """

    pair: Pair
    direction: Direction
    state: SetupState = SetupState.DISCOVERED
    strategy_versions: StrategyVersionSet
    fundamental_thesis_id: UUID | None = None
    technical_setup_type: str | None = None
    entry: Price | None = None
    stop: Price | None = None
    target: Price | None = None
    rr: FiniteDecimal | None = None
    invalidation_conditions: list[str] = Field(default_factory=list)
    refresh_triggers: list[str] = Field(default_factory=list)
    expires_at: UtcDatetime | None = None


class WatchCondition(DomainEntity):
    """Condition de surveillance confiee au Watcher (PLAN section 90).

    C'est l'objet qui permet a Hermes de dormir entre deux evenements.
    """

    setup_id: UUID | None = None
    type: WatchConditionType
    pair: Pair | None = None
    condition_payload: dict[str, str | float | bool | None] = Field(default_factory=dict)
    expires_at: UtcDatetime | None = None
    last_evaluated_at: UtcDatetime | None = None
    active: bool = True


class WatchConditionSpec(BaseModel):
    """Condition de surveillance demandee par une decision WAIT.

    `WAIT` est un etat actif (FONCTIONNEMENT section 52) : il cree une
    `WatchCondition` et laisse Hermes dormir. La decision transporte la
    demande ; le pipeline la persiste.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: WatchConditionType
    pair: Pair | None = None
    condition_payload: dict[str, str | float | bool | None] = Field(default_factory=dict)
    expires_at: UtcDatetime | None = None


class HermesDecision(DomainEntity):
    """Decision metier. Hermes en est le seul emetteur (MASTER section 1.1).

    Toute decision est persistee **avant** l'appel au Risk Engine et avant
    toute execution (PLAN section 79). Hermes ne repond jamais en texte libre
    pour une decision executable : le texte explicatif est le champ `summary`
    de ce schema (PLAN section 78).
    """

    decision: DecisionType
    pair: Pair | None = None
    direction: Direction | None = None
    setup_id: UUID | None = None
    #: Position visee par un MODIFY / CLOSE.
    position_id: UUID | None = None
    strategy_versions: StrategyVersionSet
    fundamental_thesis_id: UUID | None = None
    technical_setup_id: UUID | None = None
    entry: Price | None = None
    stop: Price | None = None
    target: Price | None = None
    rr: FiniteDecimal | None = None
    confidence: Confidence | None = None
    #: Score de qualite du setup, 0-100 (strategie technique section 21).
    #: Un hard gate n'est jamais compensable par ce score (TECH-042).
    quality_score: Score | None = None
    #: Texte explicatif de la decision (PLAN section 78).
    summary: str | None = None
    reasons: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    invalidation_conditions: list[str] = Field(default_factory=list)
    #: Conditions de surveillance a creer (WAIT surtout).
    watch_conditions: list[WatchConditionSpec] = Field(default_factory=list)
    #: Fraicheur des donnees ayant servi a la decision (PLAN section 157).
    data_as_of: UtcDatetime | None = None
    #: Snapshot de marche de reference (PLAN section 156).
    market_snapshot_id: UUID | None = None
    expires_at: UtcDatetime | None = None
    #: Devise qui **porte** le mouvement, celle du driver du jour invoque par
    #: le setup. L'union des fenetres de session rend une paire tradable des
    #: que l'une de ses devises est ouverte, sans dire laquelle : ce champ le
    #: dit, et le Risk Engine verifie que cette devise-la est bien en session.
    #:
    #: Ne pas la declarer n'ouvre rien de plus : le controle est alors
    #: rapporte non evaluable dans `checks`.
    driver_currency: CurrencyCode | None = None
    #: Session dans laquelle le setup a ete detecte. Un setup d'open de
    #: Londres ne s'execute pas en fin d'apres-midi new-yorkaise : la these
    #: qui le justifiait n'existe plus.
    setup_session: TradingSession | None = None
    #: Type de setup, confronte a ce que le plan conditionnel du matin
    #: autorisait sur cette paire (§4.7).
    setup_type: str | None = None
    #: Verdict de triangulation fondamental / technique / flux (§5.6).
    #: `INCOHERENT` interdit l'entree ; `UNKNOWN` interdit la qualite A+.
    triangulation: TriangulationVerdict | None = None


class RiskState(DomainEntity):
    """Etat journalier du Risk Engine (PLAN section 46).

    Les compteurs sont remis a zero par un reset journalier atomique ; les
    positions ouvertes ne sont jamais fermees par le reset (sheet section 4).

    Les registres par identifiant garantissent l'idempotence (MASTER §30) :
    un evenement rejoue (ordre re-place, cloture dupliquee) ne modifie jamais
    deux fois les compteurs. `reservations` porte le risque reserve par ordre
    ou position **du jour**, en % de l'equity de reference (sheet §30 :
    option stricte, reservation des le placement de l'ordre).
    """

    business_date: date
    reference_equity: Money
    daily_risk_limit: Money
    daily_risk_reserved: Money
    daily_realized_loss: Money
    new_trades_today: int = Field(default=0, ge=0)
    closed_wins_today: int = Field(default=0, ge=0)
    closed_losses_today: int = Field(default=0, ge=0)
    open_positions: int = Field(default=0, ge=0)
    lock_state: RiskLockState = RiskLockState.ACTIVE
    lock_reason: str | None = None
    reset_at: UtcDatetime
    #: Risque reserve par identifiant d'ordre/position du jour (% equity).
    reservations: dict[str, FiniteDecimal] = Field(default_factory=dict)
    #: Tous les trades inities aujourd'hui (monotone ; len = new_trades_today).
    registered_trade_ids: list[str] = Field(default_factory=list)
    #: Positions actuellement ouvertes, heritees comprises (len = open_positions).
    open_position_ids: list[str] = Field(default_factory=list)
    #: Clotures deja traitees (deduplication des evenements).
    processed_closure_ids: list[str] = Field(default_factory=list)
    #: Kill switch : collant, survit au reset journalier (sheet section 57).
    kill_switch_engaged: bool = False


class Position(DomainEntity):
    """Position broker suivie localement (PLAN section 93).

    La verite reste le broker : cet objet est reconcilie periodiquement et au
    demarrage (PLAN sections 65 et 123).
    """

    pair: Pair
    direction: Direction
    state: PositionState = PositionState.PENDING
    decision_id: UUID | None = None
    setup_id: UUID | None = None
    quantity: FiniteDecimal = Field(default=Decimal(0))
    requested_entry: Price | None = None
    filled_entry: Price | None = None
    stop: Price | None = None
    target: Price | None = None
    broker_position_id: str | None = None
    client_order_id: str | None = None
    opened_at: UtcDatetime | None = None
    closed_at: UtcDatetime | None = None
    realized_pnl: Money | None = None
    slippage: FiniteDecimal | None = None


class PostTradeReport(DomainEntity):
    """Rapport post-trade (MASTER section 4.5, PLAN section 103).

    Le resultat seul ne juge pas la qualite d'une decision : une bonne
    decision peut perdre et une mauvaise decision peut gagner.
    """

    position_id: UUID
    setup_id: UUID | None = None
    decision_id: UUID | None = None
    outcome: TradeOutcome
    decision_quality: Score
    fundamental: AnalysisQuality
    technical: AnalysisQuality
    entry_timing: EntryTimingQuality
    stop_quality: StopQuality
    target_quality: TargetQuality
    sizing_quality: SizingQuality
    execution_quality: ExecutionQuality
    what_worked: list[str] = Field(default_factory=list)
    what_failed: list[str] = Field(default_factory=list)
    unpredictable_factors: list[str] = Field(default_factory=list)
    candidate_lessons: list[str] = Field(default_factory=list)
    #: Maximum Adverse / Favorable Excursion (PLAN section 101).
    mae: FiniteDecimal | None = None
    mfe: FiniteDecimal | None = None
    time_in_trade_seconds: int | None = Field(default=None, ge=0)


# `Lesson` vit desormais dans `domain/models/learning.py` : la phase 13 lui a
# donne une hypothese structuree, des preuves typees et un historique de
# validation. Un simple `hypothesis: str` ne permettait pas de verifier les
# conditions de PLAN section 111.


class TradingSafety(BaseModel):
    """Resultat du controle de securite au demarrage (PLAN section 150).

    `status` vaut TRADING_DISABLED des qu'un seul controle echoue ; `reasons`
    liste tous les motifs pour qu'un incident soit diagnosticable sans relire
    la configuration.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: TradingStatus
    reasons: list[str] = Field(default_factory=list)
    broker_writes_allowed: bool = False

    @property
    def is_enabled(self) -> bool:
        return self.status is TradingStatus.ENABLED
