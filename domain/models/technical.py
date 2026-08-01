"""Contrats de sortie du Technical Engine (PLAN sections 25-32).

Ces modeles sont des **resultats calcules**, jamais des opinions : le moteur
technique ne raisonne pas, il produit des donnees fiables pour l'analyse
(FONCTIONNEMENT section 4.3). Chaque resultat porte son `algorithm_version`
(PLAN section 25) afin que toute analyse reste reproductible a posteriori.

`TechnicalSnapshot` fait partie des interfaces critiques a stabiliser tot
(PLAN section 139).

La couche intraday du plan d'enrichissement (etape 8) s'ajoute ici sans rien
remplacer : Dow, zones, EMA, ATR, RSI, Bollinger, chandeliers et confirmation
restent les piliers (section 8.1). Les nouveaux contrats — Quality Score
decorrele, regime de range, distance au stop en ATR(H1), pression temporelle
— sont des mesures ; l'arbitrage appartient toujours a Hermes et le veto au
Risk Engine.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import (
    CandlePatternType,
    ConfirmationStatus,
    DowRegime,
    EmaAlignment,
    MomentumDirection,
    NoTradeReason,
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
    Score,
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


#: Verdict du regime de range (plan section 8.6). `UNKNOWN` n'est pas un
#: `TRADABLE` prudent : il dit que la compression n'a pas pu etre mesuree.
RangeRegimeVerdict = Literal["TRADABLE", "RANGE_BLOCKED", "UNKNOWN"]

#: Verdict du filtre de distance au stop (plan section 8.5).
StopDistanceStatus = Literal["ACCEPTABLE", "WAIT"]

#: Les quatre composantes disjointes du Quality Score (plan section 8.9).
QualityComponentName = Literal["TREND", "LOCATION", "TIMING", "CONTEXT"]


class QualityComponentScore(BaseModel):
    """Une composante du Quality Score et son detail (plan section 8.9).

    Les sous-scores sont conserves pour l'audit, comme ceux du Zone Engine :
    il faut pouvoir expliquer pourquoi une configuration vaut 72 et pas 45.
    Dans `items`, `None` signale une information **absente** : elle n'a
    rapporte aucun point et n'a surtout pas ete remplacee par une valeur
    plausible.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: QualityComponentName
    points: FiniteDecimal = Field(ge=0)
    max_points: FiniteDecimal = Field(gt=0)
    #: points / max_points, conserve non arrondi.
    ratio: UnitRatio = Field(ge=0, le=1)
    items: dict[str, UnitRatio | None]


class QualityScore(BaseModel):
    """Score de qualite decorrele, 0-100 (plan section 8.9).

    Quatre composantes de poids fixes — Tendance 25, Localisation 25,
    Timing 20, Contexte 30 — dont les informations sont **disjointes** :
    « chaque information ne doit etre comptee qu'une seule fois ».

    Le score n'autorise rien. « Un hard gate ne peut jamais etre compense par
    un score de qualite eleve » (TECH-042) : ce modele n'expose donc
    volontairement ni seuil, ni propriete `is_tradable`, ni verdict. Il
    informe Hermes, qui decide, sous veto du Risk Engine.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    total: Score
    trend: QualityComponentScore
    location: QualityComponentScore
    timing: QualityComponentScore
    context: QualityComponentScore
    #: Informations absentes au moment du calcul, nommees. Un score bas par
    #: manque de donnees ne doit pas se lire comme un score bas par mauvaise
    #: configuration : la distinction reste visible a l'audit.
    missing_inputs: tuple[str, ...] = ()
    algorithm_version: SemVer


class RangeRegimeAssessment(BaseModel):
    """Hard gate du regime de range (plan section 8.6).

    « Dow neutre + Bollinger Band Width faible -> NO_TRADE. » Les deux
    conditions sont conjointes : un Dow directionnel leve le gate a lui seul,
    meme lorsque la compression n'a pas pu etre mesuree.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    verdict: RangeRegimeVerdict
    dow_regime: DowRegime
    #: RANGE et UNKNOWN sont tous deux « non directionnels » : un Dow
    #: indeterminable ne vaut pas une tendance.
    dow_is_neutral: bool
    band_width_percentile: UnitRatio | None = None
    threshold_percentile: UnitRatio
    #: Seul champ a lire pour agir. `UNKNOWN` ne l'ouvre pas : Dow est deja
    #: neutre et l'absence de mesure ne prouve pas l'absence de range.
    allows_new_entries: bool
    reasons: tuple[NoTradeReason, ...] = ()
    warnings: tuple[str, ...] = ()
    algorithm_version: SemVer


class StopDistanceVerdict(BaseModel):
    """Filtre de distance au stop, exprime en ATR(H1) (plan section 8.5).

    Le seuil vit dans la configuration et doit etre teste en sensibilite ; il
    reste borne a la fourchette du document (2,5 a 3 ATR H1).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    verdict: StopDistanceStatus
    #: |entree - stop|, en unites de cotation.
    distance: FiniteDecimal = Field(ge=0)
    atr_h1: FiniteDecimal = Field(gt=0)
    #: distance / ATR(H1).
    atr_multiple: FiniteDecimal = Field(ge=0)
    threshold_atr: FiniteDecimal = Field(gt=0)
    reasons: tuple[NoTradeReason, ...] = ()
    algorithm_version: SemVer


class TimePressure(BaseModel):
    """Temps restant avant les jalons de fin de journee (plan section 8.4).

    Toujours calcule par le calendrier de trading, jamais par une conversion
    horaire locale. Les compteurs sont bornes a zero ; les deux drapeaux
    levent l'ambiguite entre « zero seconde restante » et « jalon deja
    franchi », que le seul entier ne distingue pas.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    at: UtcDatetime
    trading_date: date
    seconds_to_entry_lock: int = Field(ge=0)
    seconds_to_flat: int = Field(ge=0)
    entry_lock_reached: bool
    flat_reached: bool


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

    # -- Couche intraday (plan section 8.4) --------------------------------
    # Champs optionnels : le snapshot structurel existant reste valide sans
    # eux. Ils sont volontairement types en primitives (chaines, entiers)
    # plutot qu'en modeles du moteur intraday : le contrat du snapshot ne doit
    # pas dependre d'un moteur qui evolue plus vite que lui.
    #
    # `None` signifie « non renseigne », jamais « nul ». La distinction est
    # critique sur les compteurs : `seconds_to_flat = 0` dit que le flat est
    # atteint, `None` dit que personne ne l'a calcule.

    #: Lecture du contexte Daily (obstacles et biais majeurs).
    daily_context: str | None = None
    #: Structure du swing en cours en H4.
    h4_dow_structure: str | None = None
    #: Etat du setup principal en H1.
    h1_setup_state: str | None = None
    #: Etat de l'execution en M15 (confirmation, reclaim, retest).
    m15_execution_state: str | None = None
    #: References des niveaux de la carte intraday (PDH/PDL, range Asie,
    #: high/low de session, zones H4 nocturnes, niveaux post-news).
    intraday_levels: tuple[str, ...] = ()
    #: VWAP de session ; absent tant que la session n'a pas de volume.
    session_vwap: FiniteDecimal | None = None
    #: Verdict du regime de range (`TRADABLE` / `RANGE_BLOCKED` / `UNKNOWN`).
    range_regime: str | None = None
    seconds_to_entry_lock: int | None = Field(default=None, ge=0)
    seconds_to_flat: int | None = Field(default=None, ge=0)


__all__ = [
    "BollingerBands",
    "ConfirmationAssessment",
    "DowStructure",
    "EmaSet",
    "IndicatorValue",
    "PatternMatch",
    "PatternSignal",
    "PriceExtension",
    "QualityComponentName",
    "QualityComponentScore",
    "QualityScore",
    "RangeRegimeAssessment",
    "RangeRegimeVerdict",
    "RsiIndicator",
    "StopDistanceStatus",
    "StopDistanceVerdict",
    "Swing",
    "TechnicalSnapshot",
    "TimePressure",
    "TimeframeTechnicals",
    "VolatilityAssessment",
]
