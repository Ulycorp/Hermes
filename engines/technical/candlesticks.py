"""Figures de chandeliers : regles deterministes (PLAN §28, strategie §12).

Chaque detecteur est une regle geometrique pure sur les corps et les meches.
Plusieurs figures peuvent coexister sur la meme bougie (un marteau est aussi
un pin bar haussier) : toutes les correspondances sont retournees, chacune
sous son propre type — c'est aux couches d'analyse d'interpreter.

La force (0-100) est une heuristique v1 documentee, a calibrer par backtest :

- avalements : min(100, round(50 x corps_courant / corps_precedent)) ;
- rejets (pin bar, marteau, etoile filante) : fraction de l'amplitude occupee
  par la meche dominante ;
- etoiles : fraction de retracement du corps du premier chandelier.
"""

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

from domain.enums import CandlePatternType, PatternDirection
from domain.models import Candle, PatternMatch, Price
from engines.technical.config import PatternConfig
from engines.technical.versions import algorithm_version

_VERSION = algorithm_version("candlesticks")
_HUNDRED = Decimal(100)


def _score(ratio: Decimal) -> int:
    scaled = (ratio * _HUNDRED).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return max(0, min(100, int(scaled)))


def _match(
    pattern: CandlePatternType,
    direction: PatternDirection,
    strength: int,
    involved: Sequence[Candle],
) -> PatternMatch:
    return PatternMatch(
        pattern=pattern,
        direction=direction,
        strength=strength,
        candle_open_times=[c.open_time for c in involved],
        envelope_high=Price(max(c.high.value for c in involved)),
        envelope_low=Price(min(c.low.value for c in involved)),
        signal_close_time=involved[-1].close_time,
        algorithm_version=_VERSION,
    )


def _engulfing(previous: Candle, current: Candle, config: PatternConfig) -> PatternMatch | None:
    """Avalement : le corps courant englobe le corps precedent, sens oppose."""
    if previous.body == 0 or current.body == 0:
        return None
    if current.body < previous.body * config.engulfing_min_body_ratio:
        return None
    engulfs = current.body_low <= previous.body_low and current.body_high >= previous.body_high
    if not engulfs:
        return None
    strength = _score(current.body / previous.body / 2)
    if previous.is_bearish and current.is_bullish:
        return _match(
            CandlePatternType.BULLISH_ENGULFING,
            PatternDirection.BULLISH,
            strength,
            [previous, current],
        )
    if previous.is_bullish and current.is_bearish:
        return _match(
            CandlePatternType.BEARISH_ENGULFING,
            PatternDirection.BEARISH,
            strength,
            [previous, current],
        )
    return None


def _pin_bar(candle: Candle, config: PatternConfig) -> PatternMatch | None:
    """Pin bar : meche dominante longue, corps petit (rejet de prix)."""
    full_range = candle.candle_range
    if full_range == 0:
        return None
    if candle.body > full_range * config.pin_bar_max_body_fraction:
        return None
    threshold = full_range * config.pin_bar_min_wick_fraction
    if candle.lower_wick >= threshold and candle.lower_wick > candle.upper_wick:
        return _match(
            CandlePatternType.PIN_BAR,
            PatternDirection.BULLISH,
            _score(candle.lower_wick / full_range),
            [candle],
        )
    if candle.upper_wick >= threshold and candle.upper_wick > candle.lower_wick:
        return _match(
            CandlePatternType.PIN_BAR,
            PatternDirection.BEARISH,
            _score(candle.upper_wick / full_range),
            [candle],
        )
    return None


def _hammer_like(candle: Candle, config: PatternConfig) -> PatternMatch | None:
    """Marteau (haussier) / etoile filante (baissiere), formulation sans division.

    Marteau : meche basse >= k x corps, meche haute <= k' x corps.
    """
    full_range = candle.candle_range
    if full_range == 0:
        return None
    body = candle.body
    if (
        candle.lower_wick >= body * config.hammer_min_wick_body_ratio
        and candle.upper_wick <= body * config.hammer_max_opposite_wick_body_ratio
        and candle.lower_wick > 0
    ):
        return _match(
            CandlePatternType.HAMMER,
            PatternDirection.BULLISH,
            _score(candle.lower_wick / full_range),
            [candle],
        )
    if (
        candle.upper_wick >= body * config.hammer_min_wick_body_ratio
        and candle.lower_wick <= body * config.hammer_max_opposite_wick_body_ratio
        and candle.upper_wick > 0
    ):
        return _match(
            CandlePatternType.SHOOTING_STAR,
            PatternDirection.BEARISH,
            _score(candle.upper_wick / full_range),
            [candle],
        )
    return None


def _star(
    first: Candle, center: Candle, last: Candle, config: PatternConfig
) -> PatternMatch | None:
    """Morning star / evening star (3 bougies), desactivees par defaut."""
    if first.body == 0:
        return None
    if center.body > first.body * config.star_max_center_body_ratio:
        return None
    midpoint = (first.body_low + first.body_high) / 2

    if first.is_bearish and last.is_bullish and last.close.value > midpoint:
        retrace = (last.close.value - midpoint) / first.body * 2
        return _match(
            CandlePatternType.MORNING_STAR,
            PatternDirection.BULLISH,
            _score(retrace),
            [first, center, last],
        )
    if first.is_bullish and last.is_bearish and last.close.value < midpoint:
        retrace = (midpoint - last.close.value) / first.body * 2
        return _match(
            CandlePatternType.EVENING_STAR,
            PatternDirection.BEARISH,
            _score(retrace),
            [first, center, last],
        )
    return None


def detect_patterns_at(
    candles: Sequence[Candle], index: int, *, config: PatternConfig
) -> list[PatternMatch]:
    """Figures dont la **derniere** bougie est `candles[index]`.

    L'index accepte les valeurs negatives Python (-1 = derniere bougie).
    """
    if not candles:
        return []
    if index < 0:
        index += len(candles)
    if not 0 <= index < len(candles):
        msg = f"index hors serie : {index}"
        raise ValueError(msg)

    current = candles[index]
    matches: list[PatternMatch] = []

    if index >= 1:
        engulfing = _engulfing(candles[index - 1], current, config)
        if engulfing is not None:
            matches.append(engulfing)

    pin = _pin_bar(current, config)
    if pin is not None:
        matches.append(pin)

    hammer_like = _hammer_like(current, config)
    if hammer_like is not None:
        matches.append(hammer_like)

    if config.enable_star_patterns and index >= 2:
        star = _star(candles[index - 2], candles[index - 1], current, config)
        if star is not None:
            matches.append(star)

    return matches


def detect_last(candles: Sequence[Candle], *, config: PatternConfig) -> list[PatternMatch]:
    """Figures se terminant sur la derniere bougie de la serie."""
    if not candles:
        return []
    return detect_patterns_at(candles, len(candles) - 1, config=config)
