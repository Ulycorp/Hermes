"""Jeux de bougies fixes pour les tests (PLAN section 33).

Jeux imposes : trend bullish, trend bearish, range, engulfing, ATR spike,
Bollinger squeeze. Tout est construit par des formules explicites — aucun
aleatoire — pour que chaque valeur soit verifiable a la main.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal

from domain.enums import Timeframe
from domain.models import Candle, Pair, Price

START = datetime(2026, 1, 5, tzinfo=UTC)  # un lundi
DEFAULT_PAIR = Pair("EUR_USD")
DEFAULT_MARGIN = Decimal("0.0005")


def candle(
    open_: str | Decimal,
    high: str | Decimal,
    low: str | Decimal,
    close: str | Decimal,
    *,
    index: int = 0,
    pair: Pair = DEFAULT_PAIR,
    timeframe: Timeframe = Timeframe.H1,
    start: datetime = START,
    source: str = "fixture",
    is_closed: bool = True,
) -> Candle:
    """Bougie unique entierement explicite."""
    open_time = start + timeframe.duration * index
    return Candle(
        pair=pair,
        timeframe=timeframe,
        open_time=open_time,
        close_time=open_time + timeframe.duration,
        open=Price(Decimal(open_)),
        high=Price(Decimal(high)),
        low=Price(Decimal(low)),
        close=Price(Decimal(close)),
        source=source,
        is_closed=is_closed,
    )


def make_candles(
    closes: Sequence[str | Decimal],
    *,
    pair: Pair = DEFAULT_PAIR,
    timeframe: Timeframe = Timeframe.H1,
    start: datetime = START,
    margins: Sequence[str | Decimal] | str | Decimal = DEFAULT_MARGIN,
    source: str = "fixture",
) -> list[Candle]:
    """Serie continue construite depuis les clotures.

    open[i] = close[i-1] (open[0] = close[0]) ; high/low = extremes du corps
    +/- la marge. Une marge **scalaire** est modulee deterministiquement par
    index (cycle x1/2, x3/2, x1, x2) : avec open = close precedent, deux
    marges strictement egales donneraient le meme plus-haut a la bougie de
    pic et a la suivante, et les comparaisons strictes de la detection de
    swings n'y verraient jamais d'extremum. Passer une **liste** pour un
    controle exact (c'est ainsi qu'on fabrique un choc d'ATR).
    """
    decimals = [Decimal(value) for value in closes]
    if isinstance(margins, str | Decimal):
        base = Decimal(margins)
        cycle = (Decimal(1), Decimal(3), Decimal(2), Decimal(4))
        margin_list = [base * cycle[i % 4] / 2 for i in range(len(decimals))]
    else:
        margin_list = [Decimal(value) for value in margins]
        if len(margin_list) != len(decimals):
            msg = "margins doit etre alignee sur closes"
            raise ValueError(msg)

    candles: list[Candle] = []
    previous_close = decimals[0]
    for i, close_value in enumerate(decimals):
        open_value = previous_close
        margin = margin_list[i]
        open_time = start + timeframe.duration * i
        candles.append(
            Candle(
                pair=pair,
                timeframe=timeframe,
                open_time=open_time,
                close_time=open_time + timeframe.duration,
                open=Price(open_value),
                high=Price(max(open_value, close_value) + margin),
                low=Price(min(open_value, close_value) - margin),
                close=Price(close_value),
                source=source,
                is_closed=True,
            )
        )
        previous_close = close_value
    return candles


def _wave_closes(
    *,
    count: int,
    base: Decimal,
    trend_step: Decimal,
    amplitude: Decimal,
) -> list[Decimal]:
    """Clotures en zigzag deterministe : derive lineaire + cycle triangulaire."""
    cycle = [0, 2, 4, 5, 4, 2, 0, -2, -4, -5, -4, -2]
    unit = amplitude / 5
    return [base + trend_step * i + unit * cycle[i % len(cycle)] for i in range(count)]


def bullish_trend(count: int = 260, *, timeframe: Timeframe = Timeframe.H1) -> list[Candle]:
    """Tendance haussiere reguliere avec pullbacks (HH/HL)."""
    closes = _wave_closes(
        count=count,
        base=Decimal("1.0800"),
        trend_step=Decimal("0.0004"),
        amplitude=Decimal("0.0015"),
    )
    return make_candles(closes, timeframe=timeframe)


def bearish_trend(count: int = 260, *, timeframe: Timeframe = Timeframe.H1) -> list[Candle]:
    """Tendance baissiere reguliere (LH/LL)."""
    closes = _wave_closes(
        count=count,
        base=Decimal("1.2500"),
        trend_step=Decimal("-0.0004"),
        amplitude=Decimal("0.0015"),
    )
    return make_candles(closes, timeframe=timeframe)


def range_market(count: int = 260, *, timeframe: Timeframe = Timeframe.H1) -> list[Candle]:
    """Oscillation sans derive : structure en range."""
    closes = _wave_closes(
        count=count,
        base=Decimal("1.1000"),
        trend_step=Decimal(0),
        amplitude=Decimal("0.0040"),
    )
    return make_candles(closes, timeframe=timeframe)


def engulfing_setup() -> list[Candle]:
    """Descente reguliere puis avalement haussier sur la derniere bougie."""
    closes = [Decimal("1.1000") - Decimal("0.0010") * i for i in range(10)]
    candles = make_candles(closes)
    last = candles[-1]
    # Bougie haussiere dont le corps engloutit le corps precedent.
    engulfing = candle(
        str(last.close.value - Decimal("0.0002")),
        str(last.open.value + Decimal("0.0015")),
        str(last.close.value - Decimal("0.0007")),
        str(last.open.value + Decimal("0.0010")),
        index=len(candles),
    )
    return [*candles, engulfing]


def atr_spike(calm: int = 60, spike: int = 6) -> list[Candle]:
    """Marche calme puis explosion d'amplitude (choc de volatilite)."""
    closes = _wave_closes(
        count=calm + spike,
        base=Decimal("1.1000"),
        trend_step=Decimal(0),
        amplitude=Decimal("0.0008"),
    )
    margins: list[Decimal] = [Decimal("0.0002")] * calm + [Decimal("0.0060")] * spike
    return make_candles(closes, margins=margins)


def bollinger_squeeze(wide: int = 80, tight: int = 30) -> list[Candle]:
    """Oscillation large puis compression marquee (squeeze)."""
    wide_closes = _wave_closes(
        count=wide,
        base=Decimal("1.1000"),
        trend_step=Decimal(0),
        amplitude=Decimal("0.0050"),
    )
    tight_closes = _wave_closes(
        count=tight,
        base=Decimal("1.1000"),
        trend_step=Decimal(0),
        amplitude=Decimal("0.0004"),
    )
    return make_candles([*wide_closes, *tight_closes])
