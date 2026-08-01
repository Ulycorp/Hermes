"""Contrats d'entree/sortie du Risk MCP (MASTER section 8.5)."""

from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import (
    LiquidityTier,
    NoTradeReason,
    RegulatorState,
    TradingPhase,
    TriangulationVerdict,
    VetoStrength,
)
from domain.models import (
    DailyRoutineState,
    FiniteDecimal,
    InstrumentMetadata,
    Money,
    Pair,
    PortfolioContext,
    PositionSize,
    Price,
    RiskEvaluation,
    TradeProposal,
    TradingDay,
    TradingGateEvaluation,
    UtcDatetime,
)
from mcp.common.models import ScheduledEventInput

_FROZEN = ConfigDict(extra="forbid", frozen=True)


class EvaluateTradeQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    proposal: TradeProposal
    portfolio: PortfolioContext | None = None
    instrument: InstrumentMetadata | None = None
    now: UtcDatetime | None = None


class RiskVerdict(BaseModel):
    """Verdict du Risk Engine, **sans jeton d'approbation**.

    `RiskEvaluation.approval` est retire ici volontairement. Le jeton est un
    moyen d'ecrire chez le broker : il circule du Risk Engine vers l'Execution
    Gateway (MASTER section 9), jamais dans le contexte d'un LLM ou il
    pourrait etre journalise, recopie ou rejoue. Retirer le jeton n'enleve
    rien a Hermes, qui n'execute jamais lui-meme.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    evaluation: RiskEvaluation
    #: Rappel explicite : un verdict n'est pas une autorisation d'executer.
    approval_issued: bool


class SizingQuery(BaseModel):
    """Arguments de `calculate_position_size`.

    L'equity n'est **pas** un argument : elle vient de l'etat journalier
    (RISK-030, equity de reference figee pour la journee). Un appelant ne
    peut donc pas gonfler la taille en declarant un capital fictif.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    risk_pct: FiniteDecimal = Field(gt=0)
    entry: Price
    stop: Price
    instrument: InstrumentMetadata
    now: UtcDatetime | None = None


class SizingResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sizing: PositionSize
    reference_equity: Money


class MomentQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    now: UtcDatetime | None = None


class DailyRisk(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    business_date: date
    reference_equity: Money
    daily_risk_limit: Money
    daily_risk_reserved: Money
    daily_realized_loss: Money
    remaining: Money
    remaining_pct: FiniteDecimal
    lock_state: str = Field(min_length=1)


class RemainingBudget(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    remaining: Money
    remaining_pct: FiniteDecimal
    #: Plus petit niveau de risque autorise (0,5 %) ; en dessous, aucun trade.
    minimum_trade_risk_pct: FiniteDecimal
    #: True si le budget restant permet encore le plus petit trade (sheet §20).
    allows_new_trade: bool


class PortfolioRisk(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    open_positions: int = Field(ge=0)
    reserved_pct: FiniteDecimal
    max_portfolio_risk_pct: FiniteDecimal | None = None
    within_limit: bool


class TradeSlots(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    new_trades_today: int = Field(ge=0)
    max_new_trades_per_day: int = Field(ge=0)
    new_trades_remaining: int = Field(ge=0)
    open_positions: int = Field(ge=0)
    max_open_positions: int = Field(ge=0)
    open_slots_remaining: int = Field(ge=0)
    lock_state: str = Field(min_length=1)


# ---------------------------------------------------------------------------
# Journee logique, regulateur et controles de session (plan section 15.7)
# ---------------------------------------------------------------------------


class MomentOnlyQuery(BaseModel):
    """Instant d'observation, par defaut maintenant."""

    model_config = _FROZEN

    at: UtcDatetime | None = None


class TradingDayState(BaseModel):
    """Journee logique, avancement de la routine et jalons horaires.

    Deux sources distinctes, volontairement gardees distinctes : la journee et
    la routine viennent de la base (elles sont ecrites par le reset de 23h00 et
    par le Scheduler), les jalons viennent du calendrier (ils sont purs et se
    recalculent). Melanger les deux ferait passer un jalon calcule pour un fait
    persiste.

    `routine` a `None` signifie que la journee existe mais que sa machine de
    routine n'a pas encore ete creee ; l'avertissement le dit. La phase reste
    lisible dans tous les cas, parce qu'elle ne depend que de l'horloge.
    """

    model_config = _FROZEN

    at: UtcDatetime
    trading_day: TradingDay
    routine: DailyRoutineState | None = None
    #: Lecture de l'horloge, independante de l'avancement reel de la routine :
    #: l'ecart entre les deux est precisement ce qu'il faut pouvoir voir.
    phase: TradingPhase
    entry_lock_at: UtcDatetime
    pre_flat_at: UtcDatetime
    flat_deadline_at: UtcDatetime
    seconds_to_flat: int = Field(ge=0)
    #: Vendredi : entry lock avance, flat avance, risque reduit d'un cran.
    friday_rule_active: bool
    next_phase: TradingPhase | None = None
    next_boundary_at: UtcDatetime | None = None
    warnings: tuple[str, ...] = ()


class RegulatorQuery(BaseModel):
    """Arguments du regulateur statistique.

    Aucune serie de R n'est acceptee en argument : elle vient du depot des
    trades clos. Un appelant qui pourrait fournir son propre echantillon
    pourrait desserrer le regulateur en choisissant ses trades.
    """

    model_config = _FROZEN

    at: UtcDatetime | None = None


class SessionGateQuery(BaseModel):
    """Arguments des onze controles de session (plan section 11.7).

    Chaque champ vient du composant qui fait autorite et qu'un serveur MCP ne
    peut pas interroger : le tier de liquidite de la classification
    d'instruments, les trois identifiants du Morning Brief, le veto et la
    triangulation de l'analyse fondamentale. Les defauts sont **refusants** —
    un tier absent vaut « non tradable », jamais « probablement tier 1 » :
    un refus coute une occasion, une hypothese coute une position.

    `events` alimente le blackout. Sans lui, la fenetre de silence n'a pas ete
    verifiee, et le rapport le dit plutot que de laisser croire au silence.
    """

    model_config = _FROZEN

    pair: Pair
    at: UtcDatetime | None = None
    events: tuple[ScheduledEventInput, ...] = ()
    liquidity_tier: LiquidityTier | None = None
    morning_brief_id: UUID | None = None
    watchlist_entry_id: UUID | None = None
    conditional_plan_id: UUID | None = None
    #: Seule exception a l'exigence de contexte : evenement critique asiatique.
    critical_asian_event: bool = False
    background_veto: VetoStrength = VetoStrength.NONE
    triangulation: TriangulationVerdict = TriangulationVerdict.UNKNOWN
    regulator: RegulatorState = RegulatorState.NORMAL


class SessionGateReport(BaseModel):
    """Verdict horaire du calendrier et freins de session du Risk Engine.

    `session_reasons` vide signifie « aucun frein de session » et **jamais**
    « trade autorise » : le budget, les verrous de journee, la geometrie et le
    sizing restent a evaluer par `evaluate_trade`, et le Risk Engine garde son
    veto. Aucun champ de ce modele ne porte de decision.

    `blackout_checked` est faux quand aucun evenement n'a ete transmis. La
    distinction compte : « aucune publication en cours » et « publication non
    verifiee » ne donnent pas le meme droit d'entrer.
    """

    model_config = _FROZEN

    gate: TradingGateEvaluation
    session_reasons: tuple[NoTradeReason, ...] = ()
    blackout_checked: bool
    warnings: tuple[str, ...] = ()
