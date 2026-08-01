"""Extraction des niveaux candidats (PLAN section 37).

Sources imposees par le document :

    swing highs / swing lows / consolidations / breakout origins /
    reaction clusters

Chaque niveau porte son `confirmed_at` : la discipline anti look-ahead de la
phase 2 se propage ici. Un niveau issu d'un swing n'existe pas avant la
confirmation du swing ; un niveau issu d'une bougie n'existe qu'a sa cloture.

Un niveau exige un ATR disponible a son indice (sinon impossible de
normaliser les seuils) : pendant le warmup ATR, aucun niveau n'est emis.
"""

from collections.abc import Sequence
from decimal import Decimal

from domain.enums import LevelOrigin, SwingKind
from domain.models import CandidateLevel, Candle, Price, Swing
from engines.zones.config import LevelConfig


def _from_swings(swings: Sequence[Swing]) -> list[CandidateLevel]:
    return [
        CandidateLevel(
            price=swing.price,
            origin=(
                LevelOrigin.SWING_HIGH if swing.kind is SwingKind.HIGH else LevelOrigin.SWING_LOW
            ),
            at=swing.at,
            confirmed_at=swing.confirmed_at,
            impulse_atr=swing.atr_distance,
        )
        for swing in swings
    ]


def _from_consolidations(
    candles: Sequence[Candle],
    atr_values: Sequence[Decimal | None],
    config: LevelConfig,
) -> list[CandidateLevel]:
    """Bornes des fenetres de faible amplitude (zones de consolidation)."""
    levels: list[CandidateLevel] = []
    window = config.consolidation_window
    for end in range(window - 1, len(candles)):
        atr_value = atr_values[end]
        if atr_value is None or atr_value <= 0:
            continue
        chunk = candles[end - window + 1 : end + 1]
        high = max(candle.high.value for candle in chunk)
        low = min(candle.low.value for candle in chunk)
        if high - low > atr_value * config.consolidation_max_range_atr:
            continue
        confirmed_at = chunk[-1].close_time
        levels.append(
            CandidateLevel(
                price=Price(high),
                origin=LevelOrigin.CONSOLIDATION_HIGH,
                at=chunk[0].open_time,
                confirmed_at=confirmed_at,
            )
        )
        levels.append(
            CandidateLevel(
                price=Price(low),
                origin=LevelOrigin.CONSOLIDATION_LOW,
                at=chunk[0].open_time,
                confirmed_at=confirmed_at,
            )
        )
    return levels


def _from_breakout_origins(
    candles: Sequence[Candle],
    atr_values: Sequence[Decimal | None],
    config: LevelConfig,
) -> list[CandidateLevel]:
    """Origine des impulsions : le niveau d'ou est parti un mouvement fort.

    Pour une impulsion haussiere, l'origine est le plus bas de la bougie ;
    pour une impulsion baissiere, son plus haut.
    """
    levels: list[CandidateLevel] = []
    for index, candle in enumerate(candles):
        atr_value = atr_values[index]
        if atr_value is None or atr_value <= 0:
            continue
        if candle.candle_range < atr_value * config.impulse_min_atr:
            continue
        levels.append(
            CandidateLevel(
                price=candle.low if candle.is_bullish else candle.high,
                origin=LevelOrigin.BREAKOUT_ORIGIN,
                at=candle.open_time,
                confirmed_at=candle.close_time,
                impulse_atr=candle.candle_range / atr_value,
            )
        )
    return levels


def _from_reactions(
    candles: Sequence[Candle],
    atr_values: Sequence[Decimal | None],
    config: LevelConfig,
) -> list[CandidateLevel]:
    """Extremes de rejet : une meche longue = le marche a refuse ce prix."""
    levels: list[CandidateLevel] = []
    for index, candle in enumerate(candles):
        atr_value = atr_values[index]
        if atr_value is None or atr_value <= 0:
            continue
        threshold = atr_value * config.reaction_min_wick_atr
        if candle.lower_wick >= threshold:
            levels.append(
                CandidateLevel(
                    price=candle.low,
                    origin=LevelOrigin.REACTION_LOW,
                    at=candle.open_time,
                    confirmed_at=candle.close_time,
                    impulse_atr=candle.lower_wick / atr_value,
                )
            )
        if candle.upper_wick >= threshold:
            levels.append(
                CandidateLevel(
                    price=candle.high,
                    origin=LevelOrigin.REACTION_HIGH,
                    at=candle.open_time,
                    confirmed_at=candle.close_time,
                    impulse_atr=candle.upper_wick / atr_value,
                )
            )
    return levels


def extract_levels(
    candles: Sequence[Candle],
    swings: Sequence[Swing],
    atr_values: Sequence[Decimal | None],
    *,
    config: LevelConfig,
) -> list[CandidateLevel]:
    """Collecte tous les niveaux candidats d'une serie de bougies cloturees.

    Raises:
        ValueError: si la serie ATR n'est pas alignee sur les bougies.
    """
    if len(atr_values) != len(candles):
        msg = "serie ATR non alignee sur la serie de bougies"
        raise ValueError(msg)

    levels = _from_swings(swings)
    if config.enable_consolidations:
        levels += _from_consolidations(candles, atr_values, config)
    if config.enable_breakout_origins:
        levels += _from_breakout_origins(candles, atr_values, config)
    if config.enable_reactions:
        levels += _from_reactions(candles, atr_values, config)

    # Ordre canonique : le resultat ne doit pas dependre de l'ordre de
    # collecte des sources.
    levels.sort(key=lambda level: (level.price.value, level.at, level.origin.value))
    return levels
