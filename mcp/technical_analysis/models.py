"""Contrats d'entree/sortie du Technical Analysis MCP (MASTER section 8.3).

Toutes les sorties portent `as_of`, `candle_count` et `warnings` : un champ
absent doit toujours s'expliquer (warmup insuffisant, aucune bougie), jamais
laisser deviner (PLAN section 151).
"""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import Direction, Timeframe
from domain.models import (
    BollingerBands,
    ConfirmationAssessment,
    DowStructure,
    EmaSet,
    FiniteDecimal,
    IndicatorValue,
    ObstacleReport,
    Pair,
    PatternMatch,
    PatternSignal,
    Price,
    RsiIndicator,
    Swing,
    UtcDatetime,
    VolatilityAssessment,
)


class TimeframeQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    pair: Pair
    timeframe: Timeframe = Timeframe.H1
    as_of: UtcDatetime | None = None
    count: int = Field(default=300, ge=50, le=2000)


class MultiTimeframeQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    pair: Pair
    as_of: UtcDatetime | None = None
    count: int = Field(default=300, ge=50, le=2000)


class TimeframeReport(BaseModel):
    """Socle commun : de quoi savoir sur quoi le calcul a porte."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    pair: Pair
    timeframe: Timeframe
    as_of: UtcDatetime
    candle_count: int = Field(ge=0)
    warnings: list[str] = Field(default_factory=list)


class SwingReport(TimeframeReport):
    swings: list[Swing] = Field(default_factory=list)


class DowReport(TimeframeReport):
    dow: DowStructure | None = None


class EmaReport(TimeframeReport):
    ema: EmaSet | None = None


class AtrReport(TimeframeReport):
    atr: IndicatorValue | None = None
    volatility: VolatilityAssessment | None = None


class RsiReport(TimeframeReport):
    rsi: RsiIndicator | None = None


class BollingerReport(TimeframeReport):
    bollinger: BollingerBands | None = None


class IndicatorReport(TimeframeReport):
    """Bloc complet d'indicateurs (PLAN section 70 : `get_indicators`)."""

    ema: EmaSet | None = None
    atr: IndicatorValue | None = None
    rsi: RsiIndicator | None = None
    bollinger: BollingerBands | None = None
    volatility: VolatilityAssessment | None = None
    last_close: Price | None = None


class PatternReport(TimeframeReport):
    patterns: list[PatternMatch] = Field(default_factory=list)
    signal: PatternSignal | None = None


class ConfirmationReport(TimeframeReport):
    """Verdict de la bougie de confirmation.

    La strategie technique exige une bougie de confirmation sur une zone
    pertinente avant toute entree ; l'outil rend le verdict calcule, pas une
    autorisation de trader.
    """

    confirmation: ConfirmationAssessment | None = None
    pattern: PatternMatch | None = None


class SetupMetricsQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    pair: Pair
    direction: Direction
    entry: Price
    stop: Price
    target: Price
    as_of: UtcDatetime | None = None
    count: int = Field(default=300, ge=50, le=2000)

    @model_validator(mode="after")
    def _check_geometry(self) -> Self:
        """Stop et target doivent encadrer l'entree, dans le bon sens.

        Le controle vit dans le schema : une geometrie incoherente devient
        `INVALID_ARGUMENTS` a la validation, pas une erreur de dependance
        opaque au fond du moteur.
        """
        entry, stop, target = self.entry.value, self.stop.value, self.target.value
        coherent = (
            stop < entry < target if self.direction is Direction.LONG else target < entry < stop
        )
        if not coherent:
            msg = (
                f"geometrie incoherente pour un {self.direction.value} : "
                f"entry={entry}, stop={stop}, target={target}"
            )
            raise ValueError(msg)
        return self


class SetupMetrics(BaseModel):
    """Metriques geometriques d'un setup.

    Aucune verdict : ni TRADE, ni WAIT, ni NO_TRADE. L'arbitrage appartient a
    Hermes, et le veto au Risk Engine (invariants 1 et 2). En particulier,
    `reward_risk` est une mesure — le Risk Engine recalcule la sienne et ne
    fait jamais confiance a une valeur transmise.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    pair: Pair
    direction: Direction
    as_of: UtcDatetime
    entry: Price
    stop: Price
    target: Price
    stop_distance: FiniteDecimal
    target_distance: FiniteDecimal
    reward_risk: FiniteDecimal | None = None
    atr: FiniteDecimal | None = None
    obstacles: ObstacleReport
    warnings: list[str] = Field(default_factory=list)
