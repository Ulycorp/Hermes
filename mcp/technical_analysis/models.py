"""Contrats d'entree/sortie du Technical Analysis MCP (MASTER section 8.3).

Toutes les sorties portent `as_of`, `candle_count` et `warnings` : un champ
absent doit toujours s'expliquer (warmup insuffisant, aucune bougie), jamais
laisser deviner (PLAN section 151).
"""

from datetime import date
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import Direction, IntradaySetupType, Timeframe
from domain.models import (
    BollingerBands,
    ConfirmationAssessment,
    DowStructure,
    EmaSet,
    FiniteDecimal,
    IndicatorValue,
    IntradaySetupCandidate,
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
from mcp.common.models import ScheduledEventInput

_FROZEN = ConfigDict(extra="forbid", frozen=True)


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


# ---------------------------------------------------------------------------
# Carte intraday et setups du jour (plan section 15.7)
#
# `trading_day_id` est un argument **obligatoire** de tout outil qui produit
# une entite rattachee a la journee (`SessionRange`). L'identite de la journee
# appartient a la base, qui l'a creee au reset de 23h00 : la deriver ici d'une
# date produirait un identifiant qui ne designe aucune ligne, et rattacherait
# silencieusement un range asiatique a une journee inexistante. L'appelant a
# lu la routine avant d'analyser ; il porte donc cet identifiant.
# ---------------------------------------------------------------------------


class IntradayQuery(BaseModel):
    """Socle des outils intraday rattaches a une journee de trading."""

    model_config = _FROZEN

    pair: Pair
    trading_day_id: UUID
    #: Serie fine de la journee : range asiatique, extremes, VWAP, zones.
    timeframe: Timeframe = Timeframe.M15
    as_of: UtcDatetime | None = None
    count: int = Field(default=500, ge=50, le=2000)


class SessionVwapQuery(BaseModel):
    """Arguments du VWAP de session.

    Aucun `trading_day_id` : `SessionVwap` decrit une mesure, pas une entite
    persistee. Exiger l'identifiant de la journee pour lire un niveau
    reviendrait a rendre l'outil indisponible avant l'ouverture de la journee.
    """

    model_config = _FROZEN

    pair: Pair
    timeframe: Timeframe = Timeframe.M15
    as_of: UtcDatetime | None = None
    count: int = Field(default=500, ge=50, le=2000)


class PostNewsLevelsQuery(BaseModel):
    """Arguments des niveaux laisses par une publication (section 10.6)."""

    model_config = _FROZEN

    pair: Pair
    event_id: str = Field(min_length=1)
    #: Horaire reel de la publication, borne de l'impulsion.
    event_at: UtcDatetime
    timeframe: Timeframe = Timeframe.M15
    as_of: UtcDatetime | None = None
    count: int = Field(default=500, ge=50, le=2000)


class IntradaySetupQuery(IntradayQuery):
    """Arguments d'`evaluate_intraday_setup`.

    Les elements que le serveur ne peut pas observer sont des arguments
    optionnels, jamais des valeurs supposees : sans `events`, la fenetre de
    silence n'est pas verifiable et le resultat le dit ; sans `spread`, la
    condition de spread n'est pas verifiee et le candidat le porte.

    `target` est fourni par l'appelant parce que le choix de la cible depend de
    l'obstacle et du temps restant avant le flat, deux arbitrages qui
    n'appartiennent pas a un detecteur de geometrie.
    """

    setup_type: IntradaySetupType
    #: Obligatoire pour le pullback sur niveau, qui ne deduit pas son sens.
    direction: Direction | None = None
    #: Sens du driver du jour. Absent, l'alignement n'est pas verifie ;
    #: oppose, le setup est annule.
    driver_direction: Direction | None = None
    spread: FiniteDecimal | None = Field(default=None, ge=0)
    max_spread: FiniteDecimal | None = Field(default=None, ge=0)
    target: Price | None = None
    events: tuple[ScheduledEventInput, ...] = ()

    @model_validator(mode="after")
    def _check_direction(self) -> Self:
        needs_direction = self.setup_type is IntradaySetupType.INTRADAY_LEVEL_PULLBACK
        if needs_direction and self.direction is None:
            msg = (
                f"{self.setup_type.value} exige une direction : ce setup ne deduit "
                "pas son sens du marche, il verifie un appui dans un sens donne"
            )
            raise ValueError(msg)
        return self


class IntradaySetupEvaluation(BaseModel):
    """Resultat d'un detecteur de setup intraday (sections 9.7 a 9.10).

    `candidate` a `None` n'est pas une erreur : « aucune geometrie a cet
    instant » est la reponse la plus frequente et la plus saine. Elle est
    toujours accompagnee d'un `reason`, pour qu'un detecteur muet se distingue
    d'un detecteur qui a manque de donnees.

    Un candidat n'est ni une decision ni une proposition de trade : il ne porte
    pas de taille, le R/R qu'il expose est informatif, et le Risk Engine
    recalcule le sien avant tout verdict.
    """

    model_config = _FROZEN

    pair: Pair
    setup_type: IntradaySetupType
    as_of: UtcDatetime
    trading_date: date
    candidate: IntradaySetupCandidate | None = None
    #: Motif d'absence de candidat ; obligatoire quand `candidate` est absent.
    reason: str | None = None
    #: Conditions que l'outil n'a pas pu faire verifier, faute d'entree.
    warnings: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check_reason(self) -> Self:
        if self.candidate is None and not self.reason:
            msg = "absence de candidat sans motif : refuse"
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
