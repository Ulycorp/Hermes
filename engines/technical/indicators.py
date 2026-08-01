"""Indicateurs techniques : fonctions pures et deterministes (PLAN section 25).

Contrats communs :

- entree : sequences de `Decimal` (jamais de float : la reproductibilite
  prime sur la performance, MASTER section 55) ;
- sortie : liste **alignee** sur l'entree ; `None` pendant le warmup ;
- aucune donnee future n'est utilisee : la valeur a l'indice i ne depend que
  des indices <= i (pas de look-ahead par construction) ;
- memes entrees = memes sorties, a l'octet pres.

Conventions de calcul (documentees car plusieurs variantes existent) :

- EMA : amorcee par la SMA des `period` premieres valeurs, puis lissage
  k = 2 / (period + 1) ;
- RSI : lissage de Wilder ; si gains et pertes moyens sont tous deux nuls
  (serie plate), RSI = 50 (neutre) ; si seules les pertes sont nulles, 100 ;
  si seuls les gains sont nuls, 0 ;
- ATR : TR[0] = high - low, puis lissage de Wilder amorce par la moyenne des
  `period` premiers TR ;
- Bollinger : SMA +/- k x ecart-type de **population** (ddof = 0).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

ZERO = Decimal(0)
ONE = Decimal(1)
HUNDRED = Decimal(100)


def _check_period(period: int, *, minimum: int = 1) -> None:
    if period < minimum:
        msg = f"periode invalide : {period} (minimum {minimum})"
        raise ValueError(msg)


def sma(values: Sequence[Decimal], period: int) -> list[Decimal | None]:
    """Moyenne mobile simple. None avant `period` valeurs."""
    _check_period(period)
    result: list[Decimal | None] = [None] * len(values)
    if len(values) < period:
        return result
    window_sum = sum(values[:period], ZERO)
    divisor = Decimal(period)
    result[period - 1] = window_sum / divisor
    for i in range(period, len(values)):
        window_sum += values[i] - values[i - period]
        result[i] = window_sum / divisor
    return result


def ema(values: Sequence[Decimal], period: int) -> list[Decimal | None]:
    """Moyenne mobile exponentielle, amorcee par la SMA des `period` premieres."""
    _check_period(period)
    result: list[Decimal | None] = [None] * len(values)
    if len(values) < period:
        return result
    seed = sum(values[:period], ZERO) / Decimal(period)
    result[period - 1] = seed
    k = Decimal(2) / Decimal(period + 1)
    previous = seed
    for i in range(period, len(values)):
        previous = (values[i] - previous) * k + previous
        result[i] = previous
    return result


def rsi(values: Sequence[Decimal], period: int) -> list[Decimal | None]:
    """RSI de Wilder, borne [0, 100]. None avant `period + 1` valeurs."""
    _check_period(period)
    result: list[Decimal | None] = [None] * len(values)
    if len(values) < period + 1:
        return result

    divisor = Decimal(period)
    gains = ZERO
    losses = ZERO
    for i in range(1, period + 1):
        change = values[i] - values[i - 1]
        if change > 0:
            gains += change
        else:
            losses += -change
    avg_gain = gains / divisor
    avg_loss = losses / divisor
    result[period] = _rsi_value(avg_gain, avg_loss)

    smoothing = Decimal(period - 1)
    for i in range(period + 1, len(values)):
        change = values[i] - values[i - 1]
        gain = change if change > 0 else ZERO
        loss = -change if change < 0 else ZERO
        avg_gain = (avg_gain * smoothing + gain) / divisor
        avg_loss = (avg_loss * smoothing + loss) / divisor
        result[i] = _rsi_value(avg_gain, avg_loss)
    return result


def _rsi_value(avg_gain: Decimal, avg_loss: Decimal) -> Decimal:
    if avg_loss == 0 and avg_gain == 0:
        return Decimal(50)
    if avg_loss == 0:
        return HUNDRED
    if avg_gain == 0:
        return ZERO
    rs = avg_gain / avg_loss
    return HUNDRED - HUNDRED / (ONE + rs)


def true_ranges(
    highs: Sequence[Decimal],
    lows: Sequence[Decimal],
    closes: Sequence[Decimal],
) -> list[Decimal]:
    """True Range de chaque bougie ; TR[0] = high - low (pas de cloture prealable)."""
    if not len(highs) == len(lows) == len(closes):
        msg = "series high/low/close de longueurs differentes"
        raise ValueError(msg)
    result: list[Decimal] = []
    for i in range(len(highs)):
        base = highs[i] - lows[i]
        if i == 0:
            result.append(base)
            continue
        previous_close = closes[i - 1]
        result.append(max(base, abs(highs[i] - previous_close), abs(lows[i] - previous_close)))
    return result


def atr(
    highs: Sequence[Decimal],
    lows: Sequence[Decimal],
    closes: Sequence[Decimal],
    period: int,
) -> list[Decimal | None]:
    """ATR de Wilder. None avant `period` bougies. Toujours >= 0."""
    _check_period(period)
    ranges = true_ranges(highs, lows, closes)
    result: list[Decimal | None] = [None] * len(ranges)
    if len(ranges) < period:
        return result
    divisor = Decimal(period)
    current = sum(ranges[:period], ZERO) / divisor
    result[period - 1] = current
    smoothing = Decimal(period - 1)
    for i in range(period, len(ranges)):
        current = (current * smoothing + ranges[i]) / divisor
        result[i] = current
    return result


@dataclass(frozen=True)
class BollingerSeries:
    """Series alignees des bandes de Bollinger.

    `band_width` = (upper - lower) / middle ; None pendant le warmup ou si la
    bande mediane n'est pas strictement positive.
    """

    middle: list[Decimal | None]
    upper: list[Decimal | None]
    lower: list[Decimal | None]
    band_width: list[Decimal | None]


def bollinger(
    values: Sequence[Decimal],
    period: int,
    stddev_multiplier: Decimal,
) -> BollingerSeries:
    """Bandes de Bollinger (SMA +/- k x ecart-type de population)."""
    _check_period(period, minimum=2)
    if stddev_multiplier <= 0:
        msg = f"multiplicateur d'ecart-type invalide : {stddev_multiplier}"
        raise ValueError(msg)

    length = len(values)
    middle: list[Decimal | None] = [None] * length
    upper: list[Decimal | None] = [None] * length
    lower: list[Decimal | None] = [None] * length
    width: list[Decimal | None] = [None] * length

    divisor = Decimal(period)
    for i in range(period - 1, length):
        window = values[i - period + 1 : i + 1]
        mean = sum(window, ZERO) / divisor
        variance = sum(((v - mean) * (v - mean) for v in window), ZERO) / divisor
        deviation = variance.sqrt() * stddev_multiplier
        middle[i] = mean
        upper[i] = mean + deviation
        lower[i] = mean - deviation
        if mean > 0:
            width[i] = (deviation + deviation) / mean

    return BollingerSeries(middle=middle, upper=upper, lower=lower, band_width=width)


def percentile_rank(history: Sequence[Decimal], current: Decimal) -> Decimal:
    """Rang percentile inclusif de `current` dans `history` (0 < r <= 1).

    Definition : proportion des valeurs de l'historique <= current.
    L'historique doit contenir la valeur courante (fenetre glissante incluant
    le present) ; il ne doit jamais contenir de valeurs futures.
    """
    if not history:
        msg = "historique vide : percentile impossible"
        raise ValueError(msg)
    below_or_equal = sum(1 for value in history if value <= current)
    return Decimal(below_or_equal) / Decimal(len(history))
