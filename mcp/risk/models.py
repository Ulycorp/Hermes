"""Contrats d'entree/sortie du Risk MCP (MASTER section 8.5)."""

from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from domain.models import (
    FiniteDecimal,
    InstrumentMetadata,
    Money,
    PortfolioContext,
    PositionSize,
    Price,
    RiskEvaluation,
    TradeProposal,
    UtcDatetime,
)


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
