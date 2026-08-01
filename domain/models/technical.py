"""Contrats de sortie du Technical Engine (PLAN sections 25-32).

Ces modeles sont des **resultats calcules**, jamais des opinions : le moteur
technique ne raisonne pas, il produit des donnees fiables pour l'analyse
(FONCTIONNEMENT section 4.3). Chaque resultat porte son `algorithm_version`
(PLAN section 25) afin que toute analyse reste reproductible a posteriori.

`TechnicalSnapshot` fait partie des interfaces critiques a stabiliser tot
(PLAN section 139).
"""

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import (
    CandlePatternType,
    ConfirmationStatus,
    DowRegime,
    EmaAlignment,
    MomentumDirection,
    PatternDirection,
    SwingKind,
    Timeframe,
    VolatilityState,
)
from domain.models.common import (
    SCHEMA_VERSION,
    FiniteDecimal,
    Pair,
    Price,
    SemVer,
    UtcDatetime,
)

#: Ratio borne 0..1 (percentiles, fractions).
UnitRatio = FiniteDecimal


class IndicatorValue(BaseModel):
    """Valeur d'indicateur versionnee (PLAN section 25)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    period: int = Field(ge=1)
    value: FiniteDecimal
    algorithm_version: SemVer


class EmaSet(BaseModel):
    """EMA 20/50/200 et alignement (strategie technique section 8)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ema20: FiniteDecimal | None = None
    ema50: FiniteDecimal | None = None
    ema200: FiniteDecimal | None = None
    #: None tant que les trois EMA ne sont pas disponibles (warmup).
    alignment: EmaAlignment | None = None
    algorithm_version: SemVer


class RsiIndicator(BaseModel):
    """RSI et direction courte du momentum."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    period: int = Field(ge=1)
    value: FiniteDecimal = Field(ge=0, le=100)
    direction: MomentumDirection | None = None
    algorithm_version: SemVer


class BollingerBands(BaseModel):
    """Bandes de Bollinger et largeur relative (strategie section 11)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    period: int = Field(ge=2)
    stddev_multiplier: FiniteDecimal
    middle: FiniteDecimal
    upper: FiniteDecimal
    lower: FiniteDecimal
    #: (upper - lower) / middle.
    band_width: FiniteDecimal
    #: Percentile de la largeur dans la fenetre historique ; None si
    #: l'historique est insuffisant.
    band_width_percentile: UnitRatio | None = None
    #: True si la largeur est dans le bas de son historique (compression).
    #: None quand le percentile n'est pas calculable.
    squeeze: bool | None = None
    algorithm_version: SemVer


class Swing(BaseModel):
    """Point de retournement confirme (PLAN section 26).

    `confirmed_at` est posterieur au swing : l'algorithme exige `lookback`
    bougies cloturees apres l'extremum. En backtest, le swing ne peut pas
    etre utilise avant `confirmed_at`.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: SwingKind
    #: open_time de la bougie portant l'extremum.
    at: UtcDatetime
    price: Price
    #: Distance de prix entre l'extremum et l'extreme oppose de la fenetre.
    prominence: FiniteDecimal
    #: prominence / ATR au moment du swing ; None pendant le warmup ATR.
    atr_distance: FiniteDecimal | None = None
    confirmed_at: UtcDatetime


class DowStructure(BaseModel):
    """Structure Dow calculee sur les swings confirmes (PLAN section 27)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    regime: DowRegime
    last_high: Swing | None = None
    last_low: Swing | None = None
    #: Derniers labels HH/LH/HL/LL/EH/EL en ordre chronologique.
    sequence: list[str] = Field(default_factory=list)
    break_of_structure: bool = False
    swing_count: int = Field(ge=0)
    algorithm_version: SemVer


class PatternMatch(BaseModel):
    """Figure de chandelier detectee (PLAN section 28)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    pattern: CandlePatternType
    direction: PatternDirection
    #: Heuristique 0-100 (v1, a calibrer par backtest) : dominance du corps
    #: pour les avalements, fraction de meche dominante pour les rejets.
    strength: int = Field(ge=0, le=100)
    #: open_time des bougies impliquees, en ordre chronologique.
    candle_open_times: list[UtcDatetime] = Field(min_length=1)
    #: Enveloppe haute/basse des bougies impliquees (sert d'invalidation).
    envelope_high: Price
    envelope_low: Price
    #: close_time de la derniere bougie de la figure.
    signal_close_time: UtcDatetime
    algorithm_version: SemVer


class ConfirmationAssessment(BaseModel):
    """Verdict de la bougie de confirmation (PLAN section 29)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: ConfirmationStatus
    #: Detail de chaque controle ; None = non evaluable (ex. zone absente).
    checks: dict[str, bool | None]
    reasons: list[str] = Field(default_factory=list)
    algorithm_version: SemVer


class PatternSignal(BaseModel):
    """Figure detectee sur l'avant-derniere bougie + verdict de la derniere.

    Correspond au bloc `candlestick {pattern, confirmed}` du format de sortie
    de la strategie technique (section 26).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    pattern: PatternMatch
    confirmation: ConfirmationAssessment


class VolatilityAssessment(BaseModel):
    """Etat de volatilite par percentile d'ATR (PLAN section 30).

    Le percentile brut est conserve ; l'etat est None quand l'historique est
    insuffisant pour un percentile honnete.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    atr: FiniteDecimal
    percentile: UnitRatio | None = None
    state: VolatilityState | None = None
    window: int = Field(ge=1)
    sample_size: int = Field(ge=0)
    algorithm_version: SemVer


class PriceExtension(BaseModel):
    """Extension du prix en multiples d'ATR (PLAN section 31).

    Metrique brute, signee (positive = prix au-dessus de la reference).
    Elle n'est **pas** convertie en decision metier a ce stade.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    reference_name: str = Field(min_length=1)
    reference: FiniteDecimal
    atr: FiniteDecimal
    ratio: FiniteDecimal


class TimeframeTechnicals(BaseModel):
    """Vue technique complete d'un timeframe.

    Les champs None signalent un warmup insuffisant ; la liste `warnings`
    en donne la raison exacte (PLAN section 151 : ne jamais deviner).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    timeframe: Timeframe
    candle_count: int = Field(ge=0)
    data_from: UtcDatetime | None = None
    #: close_time de la derniere bougie cloturee utilisee (<= as_of).
    data_as_of: UtcDatetime | None = None
    last_close: Price | None = None
    ema: EmaSet | None = None
    atr: IndicatorValue | None = None
    volatility: VolatilityAssessment | None = None
    rsi: RsiIndicator | None = None
    bollinger: BollingerBands | None = None
    swings: list[Swing] = Field(default_factory=list)
    dow: DowStructure | None = None
    #: Figures dont la derniere bougie est la bougie la plus recente.
    patterns: list[PatternMatch] = Field(default_factory=list)
    #: Figure de l'avant-derniere bougie evaluee par la derniere.
    signal: PatternSignal | None = None
    extensions: list[PriceExtension] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TechnicalSnapshot(BaseModel):
    """Snapshot technique multi-timeframes (PLAN sections 32 et 139).

    Deterministe : memes bougies + meme configuration = meme snapshot,
    octet pour octet. Aucune horloge murale n'y figure ; `as_of` est la
    barriere anti look-ahead appliquee aux bougies.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: SemVer = SCHEMA_VERSION
    pair: Pair
    as_of: UtcDatetime
    engine_version: SemVer
    #: SHA256 de la configuration du moteur (reproductibilite).
    config_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    timeframes: dict[Timeframe, TimeframeTechnicals]
    warnings: list[str] = Field(default_factory=list)


__all__ = [
    "BollingerBands",
    "ConfirmationAssessment",
    "DowStructure",
    "EmaSet",
    "IndicatorValue",
    "PatternMatch",
    "PatternSignal",
    "PriceExtension",
    "RsiIndicator",
    "Swing",
    "TechnicalSnapshot",
    "TimeframeTechnicals",
    "VolatilityAssessment",
]
