"""Configuration du Technical Engine.

Tous les parametres dont le document metier dit qu'ils « doivent etre valides
par backtest » (N des swings, buffers ATR, seuils de percentile, ratios de
patterns...) sont regroupes ici, avec des valeurs initiales documentees. Les
valeurs par defaut ne sont **pas** considerees comme optimales (strategie
technique section 32) — backlog Q-004 / P2-002.

La configuration est figee (frozen) et possede une empreinte SHA256 : deux
snapshots portant la meme empreinte ont ete calcules avec exactement les
memes parametres.

La couche intraday (plan d'enrichissement etape 8) ajoute ici la hierarchie
des timeframes, le pouvoir exact de M15, la composition du Quality Score, le
gate de regime de range et le filtre de distance au stop en ATR(H1).
"""

import hashlib
from collections.abc import Mapping
from decimal import Decimal
from typing import Final, Literal, Self, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import STRUCTURAL_TIMEFRAMES, Timeframe
from domain.models.technical import QualityComponentName

_FROZEN = ConfigDict(extra="forbid", frozen=True)

# --------------------------------------------------------------------------
# Hierarchie des timeframes (plan sections 8.2 et 8.3)
# --------------------------------------------------------------------------

#: Timeframes de la couche intraday, du contexte vers l'execution :
#: Daily = contexte et obstacles majeurs, H4 = structure du swing en cours,
#: H1 = setup principal, M15 = execution et confirmation. Weekly reste dans
#: `STRUCTURAL_TIMEFRAMES` : il ne sert pas a executer mais a bloquer un TP.
INTRADAY_TIMEFRAMES: Final[tuple[Timeframe, ...]] = (
    Timeframe.D1,
    Timeframe.H4,
    Timeframe.H1,
    Timeframe.M15,
)

#: Ce qu'on peut demander a M15 (plan section 8.3). Le vocabulaire est
#: exhaustif : une intention absente de cette liste n'est pas « probablement
#: permise », elle est refusee bruyamment par `m15_is_allowed_to`.
M15Capability = Literal[
    "CONFIRM_RECLAIM",
    "CONFIRM_RETEST",
    "IMPROVE_ENTRY_PRICE",
    "REDUCE_STOP_DISTANCE",
    "DETECT_PULLBACK_END",
    "OVERRIDE_H1_H4",
    "TRADE_AGAINST_DRIVER",
    "JUSTIFY_ARTIFICIAL_STOP",
    "BYPASS_HIGHER_TIMEFRAME_ZONE",
]

#: « M15 peut » : ameliorer l'execution d'une these deja etablie plus haut.
M15_ALLOWED_CAPABILITIES: Final[frozenset[str]] = frozenset(
    {
        "CONFIRM_RECLAIM",
        "CONFIRM_RETEST",
        "IMPROVE_ENTRY_PRICE",
        "REDUCE_STOP_DISTANCE",
        "DETECT_PULLBACK_END",
    }
)

#: « M15 ne peut pas » : toucher a la these elle-meme. C'est la traduction
#: executable de TECH-002 — un timeframe inferieur ameliore l'execution, il ne
#: modifie jamais le scenario.
M15_FORBIDDEN_CAPABILITIES: Final[frozenset[str]] = frozenset(
    {
        "OVERRIDE_H1_H4",
        "TRADE_AGAINST_DRIVER",
        "JUSTIFY_ARTIFICIAL_STOP",
        "BYPASS_HIGHER_TIMEFRAME_ZONE",
    }
)

M15_CAPABILITIES: Final[frozenset[str]] = frozenset(get_args(M15Capability))

if M15_ALLOWED_CAPABILITIES & M15_FORBIDDEN_CAPABILITIES:
    _overlap = sorted(M15_ALLOWED_CAPABILITIES & M15_FORBIDDEN_CAPABILITIES)
    _msg = f"pouvoir M15 a la fois permis et interdit : {_overlap}"
    raise ValueError(_msg)

if M15_ALLOWED_CAPABILITIES | M15_FORBIDDEN_CAPABILITIES != M15_CAPABILITIES:
    _missing = sorted(M15_CAPABILITIES ^ (M15_ALLOWED_CAPABILITIES | M15_FORBIDDEN_CAPABILITIES))
    _msg = f"pouvoir M15 non arbitre : {_missing}"
    raise ValueError(_msg)

# --------------------------------------------------------------------------
# Composition du Quality Score (plan section 8.9)
# --------------------------------------------------------------------------

#: Table unique de composition du score : quelle information alimente quelle
#: composante. C'est elle qui rend executable l'exigence « chaque information
#: ne doit etre comptee qu'une seule fois » — une information y figure une
#: fois et une seule, et l'assertion ci-dessous echoue a l'import sinon.
QUALITY_COMPONENT_ITEMS: Final[Mapping[QualityComponentName, tuple[str, ...]]] = {
    "TREND": ("dow", "h4_h1_structure", "ema"),
    "LOCATION": ("zone", "pdh_pdl", "asia_range", "vwap", "post_news_level"),
    "TIMING": ("candlestick", "confirmation", "retest", "session"),
    "CONTEXT": ("fundamental", "driver", "volatility", "spread", "blackout", "time_remaining"),
}

_QUALITY_ITEM_SEQUENCE: Final[tuple[str, ...]] = tuple(
    item for items in QUALITY_COMPONENT_ITEMS.values() for item in items
)

#: Toutes les informations du score, sans doublon possible.
QUALITY_ITEMS: Final[frozenset[str]] = frozenset(_QUALITY_ITEM_SEQUENCE)

if len(_QUALITY_ITEM_SEQUENCE) != len(QUALITY_ITEMS):
    _duplicates = sorted(i for i in QUALITY_ITEMS if _QUALITY_ITEM_SEQUENCE.count(i) > 1)
    _msg = f"information comptee deux fois dans le Quality Score : {_duplicates}"
    raise ValueError(_msg)

if set(QUALITY_COMPONENT_ITEMS) != set(get_args(QualityComponentName)):
    _msg = "table de composition du Quality Score non exhaustive sur ses composantes"
    raise ValueError(_msg)

#: Poids des quatre composantes (plan section 8.9), somme = 100. Ce ne sont
#: pas des parametres de calibration : la decorrelation *est* la strategie.
QUALITY_TREND_POINTS: Final = Decimal(25)
QUALITY_LOCATION_POINTS: Final = Decimal(25)
QUALITY_TIMING_POINTS: Final = Decimal(20)
QUALITY_CONTEXT_POINTS: Final = Decimal(30)
QUALITY_TOTAL_POINTS: Final = Decimal(100)

# --------------------------------------------------------------------------
# Distance au stop (plan section 8.5)
# --------------------------------------------------------------------------

#: Le document donne une fourchette — « distance du stop > 2,5 a 3 ATR H1 » —
#: et non une valeur. Le seuil est donc configurable, mais borne a cette
#: fourchette : le calibrer reste possible, s'en echapper ne l'est pas.
STOP_ATR_H1_BAND_MIN: Final = Decimal("2.5")
STOP_ATR_H1_BAND_MAX: Final = Decimal("3.0")


class SwingConfig(BaseModel):
    """Detection des swings (strategie technique section 4, PLAN section 26)."""

    model_config = _FROZEN

    #: N : l'extremum doit dominer strictement les N bougies precedentes ET
    #: les N bougies suivantes. Le swing n'est confirme qu'a la cloture de la
    #: N-ieme bougie suivante.
    lookback: int = Field(default=2, ge=1)
    #: Filtre de prominence en multiples d'ATR ; 0 = filtre desactive.
    #: Lorsqu'il est actif, un candidat sans ATR disponible (warmup) est
    #: ecarte : impossible de verifier, donc refus (jamais deviner).
    min_prominence_atr: Decimal = Field(default=Decimal(0), ge=0)


class PatternConfig(BaseModel):
    """Seuils des figures de chandeliers (strategie technique section 12)."""

    model_config = _FROZEN

    #: Corps courant >= ratio x corps precedent pour un avalement.
    engulfing_min_body_ratio: Decimal = Field(default=Decimal(1), gt=0)
    #: Meche dominante >= fraction de l'amplitude totale (pin bar).
    pin_bar_min_wick_fraction: Decimal = Field(default=Decimal("0.66"), gt=0, lt=1)
    #: Corps <= fraction de l'amplitude totale (pin bar).
    pin_bar_max_body_fraction: Decimal = Field(default=Decimal("0.33"), gt=0, lt=1)
    #: Marteau / etoile filante : meche dominante >= ratio x corps...
    hammer_min_wick_body_ratio: Decimal = Field(default=Decimal(2), gt=0)
    #: ... et meche opposee <= ratio x corps.
    hammer_max_opposite_wick_body_ratio: Decimal = Field(default=Decimal(1), ge=0)
    #: Etoiles (morning/evening) : corps central <= ratio x corps du premier.
    star_max_center_body_ratio: Decimal = Field(default=Decimal("0.3"), gt=0, lt=1)
    #: Morning/evening star desactivees par defaut : le document metier ne les
    #: retient que si les tests confirment leur valeur.
    enable_star_patterns: bool = False


class VolatilityConfig(BaseModel):
    """Classification par percentile d'ATR (PLAN section 30).

    Les bornes n'ont aucune source metier chiffree : valeurs initiales a
    valider par backtest (backlog P2-002).
    """

    model_config = _FROZEN

    window: int = Field(default=90, ge=2)
    min_samples: int = Field(default=30, ge=2)
    low_threshold: Decimal = Field(default=Decimal("0.25"), gt=0, lt=1)
    high_threshold: Decimal = Field(default=Decimal("0.75"), gt=0, lt=1)
    extreme_threshold: Decimal = Field(default=Decimal("0.95"), gt=0, lt=1)

    @model_validator(mode="after")
    def _check_ordering(self) -> Self:
        if not (self.low_threshold < self.high_threshold < self.extreme_threshold):
            msg = "seuils de volatilite incoherents : exiger low < high < extreme"
            raise ValueError(msg)
        if self.min_samples > self.window:
            msg = "min_samples ne peut pas depasser window"
            raise ValueError(msg)
        return self


class BollingerWidthConfig(BaseModel):
    """Percentile de largeur des bandes et detection de compression."""

    model_config = _FROZEN

    window: int = Field(default=90, ge=2)
    min_samples: int = Field(default=30, ge=2)
    #: Compression (squeeze) si le percentile de largeur est <= ce seuil.
    squeeze_percentile: Decimal = Field(default=Decimal("0.15"), gt=0, lt=1)

    @model_validator(mode="after")
    def _check_samples(self) -> Self:
        if self.min_samples > self.window:
            msg = "min_samples ne peut pas depasser window"
            raise ValueError(msg)
        return self


class QualityConfig(BaseModel):
    """Quality Score decorrele (plan section 8.9).

    Les quatre plafonds sont geles comme ceux de `sheet.md` §58 le sont dans
    le Risk Engine : les redistribuer reviendrait a recorreler le score, donc
    a changer de strategie — cela demande une nouvelle version, pas une
    variable d'environnement.

    Le document ne pondere pas les informations *a l'interieur* d'une
    composante. Choix documente : poids egaux par defaut, avec possibilite de
    calibrer une information precise via `item_weights` (backlog). Une cle
    inconnue est refusee : une faute de frappe doit casser, pas s'ignorer.
    """

    model_config = _FROZEN

    trend_points: Decimal = Field(default=QUALITY_TREND_POINTS, frozen=True)
    location_points: Decimal = Field(default=QUALITY_LOCATION_POINTS, frozen=True)
    timing_points: Decimal = Field(default=QUALITY_TIMING_POINTS, frozen=True)
    context_points: Decimal = Field(default=QUALITY_CONTEXT_POINTS, frozen=True)
    item_weights: dict[str, Decimal] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_points(self) -> Self:
        expected = {
            "trend_points": QUALITY_TREND_POINTS,
            "location_points": QUALITY_LOCATION_POINTS,
            "timing_points": QUALITY_TIMING_POINTS,
            "context_points": QUALITY_CONTEXT_POINTS,
        }
        for field, value in expected.items():
            if getattr(self, field) != value:
                msg = (
                    f"{field} est un poids fixe du Quality Score "
                    f"(plan section 8.9) : {value} impose"
                )
                raise ValueError(msg)
        total = sum(expected.values(), Decimal(0))
        if total != QUALITY_TOTAL_POINTS:
            msg = f"la somme des composantes doit valoir {QUALITY_TOTAL_POINTS}, pas {total}"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _check_item_weights(self) -> Self:
        unknown = sorted(set(self.item_weights) - QUALITY_ITEMS)
        if unknown:
            msg = f"information inconnue du Quality Score : {unknown}"
            raise ValueError(msg)
        for item, weight in self.item_weights.items():
            if weight <= 0:
                msg = f"poids nul ou negatif pour {item} : retirer l'information, pas l'annuler"
                raise ValueError(msg)
        return self

    def max_points_for(self, component: QualityComponentName) -> Decimal:
        """Plafond de points d'une composante."""
        return {
            "TREND": self.trend_points,
            "LOCATION": self.location_points,
            "TIMING": self.timing_points,
            "CONTEXT": self.context_points,
        }[component]

    def weight_of(self, item: str) -> Decimal:
        """Poids relatif d'une information dans sa composante (1 par defaut)."""
        if item not in QUALITY_ITEMS:
            msg = f"information inconnue du Quality Score : {item}"
            raise KeyError(msg)
        return self.item_weights.get(item, Decimal(1))


class RangeRegimeConfig(BaseModel):
    """Hard gate du regime de range (plan section 8.6).

    Aucune des deux valeurs n'a de source chiffree dans le document : elles
    sont initiales et doivent passer le test de plateau de la section 8.10.
    """

    model_config = _FROZEN

    #: Nombre d'observations de Band Width exigees pour un percentile honnete.
    #: En dessous, le percentile n'est pas approxime : il est declare absent.
    lookback: int = Field(default=90, ge=2)
    #: « Band Width faible » : percentile <= ce seuil.
    low_band_width_percentile: Decimal = Field(default=Decimal("0.25"), gt=0, lt=1)


class StopDistanceConfig(BaseModel):
    """Filtre de distance au stop en ATR(H1) (plan section 8.5)."""

    model_config = _FROZEN

    #: Au-dela de ce multiple d'ATR(H1), le stop est trop loin : WAIT. La
    #: valeur de depart est le bas de la fourchette du document, parce que
    #: securite passe avant performance.
    max_stop_atr_h1: Decimal = Field(
        default=STOP_ATR_H1_BAND_MIN,
        ge=STOP_ATR_H1_BAND_MIN,
        le=STOP_ATR_H1_BAND_MAX,
    )


class TechnicalEngineConfig(BaseModel):
    """Configuration complete du moteur technique.

    Periodes de depart imposees par la strategie technique (section 32) :
    EMA 20/50/200, ATR 14, RSI 14, Bollinger 20/2.
    """

    model_config = _FROZEN

    ema_periods: tuple[int, int, int] = (20, 50, 200)
    atr_period: int = Field(default=14, ge=1)
    rsi_period: int = Field(default=14, ge=1)
    bollinger_period: int = Field(default=20, ge=2)
    bollinger_stddev: Decimal = Field(default=Decimal(2), gt=0)

    swing: SwingConfig = SwingConfig()
    patterns: PatternConfig = PatternConfig()
    volatility: VolatilityConfig = VolatilityConfig()
    bollinger_width: BollingerWidthConfig = BollingerWidthConfig()
    quality: QualityConfig = QualityConfig()
    range_regime: RangeRegimeConfig = RangeRegimeConfig()
    stop_distance: StopDistanceConfig = StopDistanceConfig()

    #: Confirmation : exiger le depassement de l'extreme de la bougie signal
    #: (strategie section 13 : « eventuel depassement » -> optionnel).
    require_break_of_signal_extreme: bool = False

    #: Nombre de bougies chargees par timeframe pour un snapshot.
    snapshot_candle_count: int = Field(default=500, ge=50, le=5000)
    #: Nombre de swings recents exposes dans le snapshot.
    snapshot_max_swings: int = Field(default=10, ge=1)
    #: Longueur maximale de la sequence Dow exposee.
    dow_sequence_length: int = Field(default=12, ge=2)
    #: Timeframes du snapshot multi-timeframes (strategie section 3).
    snapshot_timeframes: tuple[Timeframe, ...] = STRUCTURAL_TIMEFRAMES
    #: Timeframes de la couche intraday, du contexte vers l'execution
    #: (plan section 8.2). Present dans la configuration — donc dans son
    #: empreinte — pour qu'un snapshot dise avec quelle hierarchie il a ete
    #: calcule.
    intraday_timeframes: tuple[Timeframe, ...] = INTRADAY_TIMEFRAMES

    @model_validator(mode="after")
    def _check_emas(self) -> Self:
        if not all(p >= 1 for p in self.ema_periods):
            msg = "periodes EMA invalides"
            raise ValueError(msg)
        if len(set(self.ema_periods)) != 3:
            msg = "les trois periodes EMA doivent etre distinctes"
            raise ValueError(msg)
        if not self.snapshot_timeframes:
            msg = "snapshot_timeframes ne peut pas etre vide"
            raise ValueError(msg)
        if not self.intraday_timeframes:
            msg = "intraday_timeframes ne peut pas etre vide"
            raise ValueError(msg)
        if len(set(self.intraday_timeframes)) != len(self.intraday_timeframes):
            msg = "intraday_timeframes contient un doublon"
            raise ValueError(msg)
        ordered = sorted(self.intraday_timeframes, key=lambda tf: tf.duration, reverse=True)
        if tuple(ordered) != self.intraday_timeframes:
            msg = "intraday_timeframes doit aller du contexte vers l'execution (D1 -> M15)"
            raise ValueError(msg)
        return self

    def fingerprint(self) -> str:
        """SHA256 du dump JSON canonique de la configuration."""
        return hashlib.sha256(self.model_dump_json().encode("utf-8")).hexdigest()


DEFAULT_CONFIG = TechnicalEngineConfig()
