"""Contrats d'entree/sortie du Market Data MCP (MASTER section 8.1)."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import (
    DataQualityStatus,
    Direction,
    SafeHavenContext,
    Timeframe,
    TradingSession,
)
from domain.models import (
    Candle,
    CrossTriangulation,
    FiniteDecimal,
    IntradayLevel,
    Pair,
    Price,
    UtcDatetime,
)
from mcp.market_data.calendar import LiquidityBand, SessionName

_FROZEN = ConfigDict(extra="forbid", frozen=True)


class PairQuery(BaseModel):
    """Argument commun : une paire et une barriere temporelle optionnelle."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    pair: Pair
    #: Barriere anti look-ahead ; par defaut, l'instant courant.
    as_of: UtcDatetime | None = None


class Quote(BaseModel):
    """Prix de reference derive de la derniere bougie **cloturee**.

    Ce n'est pas un tick : le systeme ne dispose d'aucun flux de cotation.
    `source` et `staleness_seconds` disent exactement ce qui est renvoye, afin
    qu'une donnee perimee ne puisse jamais passer pour une donnee fraiche
    (RISK-026, MASTER section 10).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    pair: Pair
    mid: Price
    timeframe: Timeframe
    as_of: UtcDatetime
    candle_close_time: UtcDatetime
    source: str = Field(min_length=1)
    staleness_seconds: int = Field(ge=0)


class OhlcQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    pair: Pair
    timeframe: Timeframe
    count: int = Field(default=200, ge=1, le=2000)
    as_of: UtcDatetime | None = None


class HistoricalQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    pair: Pair
    timeframe: Timeframe
    start: UtcDatetime
    end: UtcDatetime
    max_candles: int = Field(default=2000, ge=1, le=2000)


class CandleWindow(BaseModel):
    """Fenetre de bougies cloturees, ordre chronologique croissant."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    pair: Pair
    timeframe: Timeframe
    as_of: UtcDatetime
    candles: list[Candle] = Field(default_factory=list)
    #: True si la fenetre a ete tronquee : jamais de coupe muette.
    truncated: bool = False


class SpreadQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    pair: Pair


class Spread(BaseModel):
    """Ecart bid/ask. Aucune source ne l'alimente aujourd'hui."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    pair: Pair
    bid: Price
    ask: Price
    spread: Decimal = Field(ge=0)
    as_of: UtcDatetime
    source: str = Field(min_length=1)


class MomentQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    at: UtcDatetime | None = None


class SessionInfo(BaseModel):
    """Sessions actives et liquidite indicative.

    `liquidity_band` decrit, il n'arbitre pas : le Gate 10 reste la
    responsabilite d'Hermes et du Risk Engine.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    at: UtcDatetime
    market_open: bool
    active_sessions: list[SessionName] = Field(default_factory=list)
    liquidity_band: LiquidityBand
    dst_aware: bool


class MarketStatus(BaseModel):
    """Etat d'ouverture du marche et prochain basculement."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    at: UtcDatetime
    is_open: bool
    next_open: UtcDatetime | None = None
    next_close: UtcDatetime | None = None
    reason: str = Field(min_length=1)


# ---------------------------------------------------------------------------
# Donnees de marche du day trading (plan section 15.7)
# ---------------------------------------------------------------------------


class SeriesQuery(BaseModel):
    """Socle des outils qui lisent une serie de bougies cloturees."""

    model_config = _FROZEN

    pair: Pair
    timeframe: Timeframe = Timeframe.M15
    count: int = Field(default=500, ge=1, le=2000)
    as_of: UtcDatetime | None = None


class SessionLevels(BaseModel):
    """Extremes de reference de la journee (plan sections 9.2 et 9.4).

    PDH et PDL sont mesures sur la **journee ouvree precedente** au sens du
    calendrier : le PDH du lundi est celui du vendredi, seance americaine
    comprise. Les extremes de session, eux, sont vivants et se deplacent tant
    que la session dure.

    Un niveau qui n'a pas pu etre calcule est **absent** de `levels` et
    explique dans `warnings`. Il n'est jamais remplace par le dernier prix
    connu : un PDH invente deplacerait un stop.
    """

    model_config = _FROZEN

    pair: Pair
    as_of: UtcDatetime
    trading_date: date
    session: TradingSession
    levels: tuple[IntradayLevel, ...] = ()
    warnings: tuple[str, ...] = ()


class TickVolumeReport(BaseModel):
    """Volume broker d'une serie, avec sa qualite (strategie technique).

    Le spot Forex n'a **aucun volume centralise** : `Candle.volume` porte un
    tick volume propre au broker, parfois absent, parfois rigoureusement
    constant. Cet outil rend donc la mesure et son degre de confiance dans le
    meme objet, jamais un chiffre nu qu'un LLM lirait comme un volume de
    marche.

    `total` et `average` restent `None` des que `status` n'est pas `FRESH` :
    une somme calculee sur une serie trouee serait une sous-estimation
    presentee comme une mesure.
    """

    model_config = _FROZEN

    pair: Pair
    timeframe: Timeframe
    as_of: UtcDatetime
    candle_count: int = Field(ge=0)
    #: Bougies portant effectivement un volume.
    samples: int = Field(ge=0)
    #: Bougies sans volume : leur nombre dit l'ampleur du trou.
    missing: int = Field(ge=0)
    #: Valeurs distinctes ; 1 sur une serie longue trahit une source
    #: synthetique, ou le volume est un remplissage et non une mesure.
    distinct_values: int = Field(ge=0)
    total: FiniteDecimal | None = None
    average: FiniteDecimal | None = None
    status: DataQualityStatus = DataQualityStatus.MISSING
    #: Motif lisible des que le statut n'est pas `FRESH`.
    reason: str | None = None


class CrossLegsQuery(BaseModel):
    """Arguments de `get_cross_legs`.

    `cross_direction` est optionnel : sans lui, l'outil se contente de rendre
    les deux jambes observees. Avec lui, il ajoute le verdict mecanique de
    triangulation — un constat de coherence, jamais une autorisation.
    """

    model_config = _FROZEN

    pair: Pair
    timeframe: Timeframe = Timeframe.H1
    count: int = Field(default=48, ge=2, le=2000)
    as_of: UtcDatetime | None = None
    cross_direction: Direction | None = None


class LegObservation(BaseModel):
    """Mouvement observe sur une jambe en dollar.

    `direction` vaut `None` quand la jambe n'a pas bouge ou n'a pas pu etre
    lue : la triangulation traite alors la jambe comme non observee et rend
    `UNKNOWN`, ce qui est une information et non un feu vert.
    """

    model_config = _FROZEN

    pair: Pair
    reference: Price | None = None
    last: Price | None = None
    change: FiniteDecimal | None = None
    direction: Direction | None = None
    candle_count: int = Field(ge=0)


class CrossLegs(BaseModel):
    """Les deux jambes en dollar d'une croix (plan section 6.11).

    « Une croix n'est jamais un marche independant : c'est un produit de deux
    jambes. » L'outil fournit la matiere du controle ; il ne decide rien.

    `applicable` est faux pour une paire qui contient deja le dollar — elle
    *est* une jambe — ou dont une devise sort de la hierarchie de cotation
    connue. Le motif est alors dans `warnings`.
    """

    model_config = _FROZEN

    pair: Pair
    as_of: UtcDatetime
    timeframe: Timeframe
    applicable: bool
    cross: LegObservation | None = None
    leg_a: LegObservation | None = None
    leg_b: LegObservation | None = None
    #: Verdict mecanique, present seulement si `cross_direction` a ete fourni.
    triangulation: CrossTriangulation | None = None
    warnings: tuple[str, ...] = ()


class CommodityQuery(BaseModel):
    model_config = _FROZEN

    timeframe: Timeframe = Timeframe.H1
    count: int = Field(default=24, ge=2, le=2000)
    as_of: UtcDatetime | None = None


class ChinaQuery(BaseModel):
    """Arguments de `get_cnh_context`.

    Le CNH est un prix : l'outil le lit dans les bougies. Le PMI et le
    sentiment asiatique sont des donnees macro, sans source branchee. Ils sont
    donc acceptes de l'appelant **s'il les connait**, et restent absents sinon
    — jamais deduits du CNH, ce qui reviendrait a fabriquer une donnee macro a
    partir d'un prix.
    """

    model_config = _FROZEN

    timeframe: Timeframe = Timeframe.H1
    count: int = Field(default=24, ge=2, le=2000)
    as_of: UtcDatetime | None = None
    china_pmi: FiniteDecimal | None = None
    asian_sentiment: SafeHavenContext = SafeHavenContext.UNKNOWN
