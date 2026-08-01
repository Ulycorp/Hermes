"""Contrats du post-trade (PLAN sections 99-104, MASTER section 46).

    « A POSITION_CLOSED, creer immediatement un snapshot immuable :
      TradeClosureSnapshot. » (PLAN section 99)

Le figeage est la premiere etape et la plus importante : sans lui, une
analyse produite des jours plus tard travaillerait sur un etat qui a bouge —
zones recalculees, equity differente, regles peut-etre versionnees autrement.
Un `TradeClosureSnapshot` est **immuable** (`frozen=True`) et porte tout ce
qui a servi a decider.

La reconstruction de la chronologie (section 100) et le chemin de prix
(section 101) sont calcules par du code, jamais par un LLM (invariant 3) :
l'agent post-trade recoit le dossier deja etabli et juge le **processus**,
pas seulement le resultat (section 102).
"""

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import Direction, TradeOutcome
from domain.models.common import (
    SCHEMA_VERSION,
    CurrencyCode,
    DomainEntity,
    FiniteDecimal,
    Money,
    Pair,
    Price,
    SemVer,
    StrategyVersionSet,
    UtcDatetime,
)

_FROZEN = ConfigDict(extra="forbid", frozen=True)


class TimelineEvent(BaseModel):
    """Un jalon de la vie du trade (PLAN section 100)."""

    model_config = _FROZEN

    #: FUNDAMENTAL_ANALYSIS, TECHNICAL_ANALYSIS, DECISION, RISK_EVALUATION,
    #: ORDER, FILL, MARKET_EVENT, MODIFICATION, EXIT.
    kind: str = Field(min_length=1)
    at: UtcDatetime
    detail: str = Field(min_length=1)
    reference_id: str | None = None


class TradeTimeline(BaseModel):
    """Chronologie reconstruite du trade (PLAN section 100)."""

    model_config = _FROZEN

    events: list[TimelineEvent] = Field(default_factory=list)
    #: Delai entre la decision et le fill : mesure la latence du systeme.
    decision_to_fill_seconds: int | None = None
    #: Delai entre l'analyse et la decision : mesure la fraicheur.
    analysis_to_decision_seconds: int | None = None
    warnings: list[str] = Field(default_factory=list)

    def first(self, kind: str) -> TimelineEvent | None:
        return next((event for event in self.events if event.kind == kind), None)


class PricePath(BaseModel):
    """Chemin de prix du trade (PLAN section 101).

    Les valeurs viennent des instantanes persistes par le moniteur ; quand
    ils manquent, les champs restent `None` et un avertissement le dit —
    jamais une interpolation.
    """

    model_config = _FROZEN

    mae: FiniteDecimal | None = None
    mfe: FiniteDecimal | None = None
    mae_r: FiniteDecimal | None = None
    mfe_r: FiniteDecimal | None = None
    time_to_mae_seconds: int | None = None
    time_to_mfe_seconds: int | None = None
    time_in_trade_seconds: int | None = None
    #: Resultat en multiples de R : la mesure comparable entre trades.
    realized_r: FiniteDecimal | None = None
    sample_size: int = Field(default=0, ge=0)
    warnings: list[str] = Field(default_factory=list)


class TradeClosureSnapshot(DomainEntity):
    """Photo immuable prise a la cloture (PLAN section 99).

    Tout ce qui est necessaire a l'analyse post-trade est **copie** ici : rien
    n'est relu plus tard dans un etat qui aura bouge.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    position_id: str = Field(min_length=1)
    decision_id: str | None = None
    setup_id: str | None = None
    pair: Pair
    direction: Direction
    outcome: TradeOutcome
    strategy_versions: StrategyVersionSet

    entry: Price
    stop: Price | None = None
    target: Price | None = None
    exit_price: Price | None = None
    quantity: FiniteDecimal = Field(ge=0)
    realized_pnl: Money | None = None
    slippage: FiniteDecimal | None = None

    opened_at: UtcDatetime
    closed_at: UtcDatetime
    close_reason: str | None = None

    timeline: TradeTimeline
    price_path: PricePath
    #: Rapports d'analystes tels qu'ils etaient au moment de la decision.
    analyses: list[dict[str, object]] = Field(default_factory=list)
    #: Decision d'Hermes, telle qu'elle a ete persistee.
    decision: dict[str, object] | None = None
    #: Verdict du Risk Engine, tel qu'il a ete persiste.
    risk_evaluation: dict[str, object] | None = None


class PostTradeSummary(BaseModel):
    """Resume renvoye a Hermes apres analyse (MASTER section 46, etape 11)."""

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    position_id: str = Field(min_length=1)
    pair: Pair
    outcome: TradeOutcome
    decision_quality: int = Field(ge=0, le=100)
    realized_r: FiniteDecimal | None = None
    headline: str = Field(min_length=1)
    candidate_lessons: list[str] = Field(default_factory=list)
    currency: CurrencyCode | None = None


__all__ = [
    "PostTradeSummary",
    "PricePath",
    "TimelineEvent",
    "TradeClosureSnapshot",
    "TradeTimeline",
]
