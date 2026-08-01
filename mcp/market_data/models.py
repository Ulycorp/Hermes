"""Contrats d'entree/sortie du Market Data MCP (MASTER section 8.1)."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import Timeframe
from domain.models import Candle, Pair, Price, UtcDatetime
from mcp.market_data.calendar import LiquidityBand, SessionName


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
