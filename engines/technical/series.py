"""Preparation et validation d'une serie de bougies.

C'est ici que s'applique la **barriere anti look-ahead** du moteur : quelle
que soit la source, une bougie non cloturee ou cloturee apres `as_of` ne
franchit jamais cette frontiere (PLAN sections 24 et 34).
"""

from datetime import datetime

from domain.enums import Timeframe
from domain.models import Candle, Pair


def prepare_series(
    candles: list[Candle],
    *,
    pair: Pair,
    timeframe: Timeframe,
    as_of: datetime,
) -> list[Candle]:
    """Filtre, trie et valide une serie de bougies pour l'analyse.

    - ecarte les bougies non cloturees et celles cloturees apres `as_of`
      (barriere anti look-ahead, appliquee avant toute validation) ;
    - trie par open_time croissant ;
    - refuse explicitement (ValueError) : mauvaise paire, mauvais timeframe,
      doublons d'open_time, chevauchements temporels. Ces situations sont des
      corruptions de donnees, pas des cas a rattraper silencieusement.
    """
    kept = sorted(
        (c for c in candles if c.is_closed and c.close_time <= as_of),
        key=lambda c: c.open_time,
    )

    previous: Candle | None = None
    for candle in kept:
        if candle.pair != pair:
            msg = f"serie corrompue : paire {candle.pair} au lieu de {pair}"
            raise ValueError(msg)
        if candle.timeframe is not timeframe:
            msg = (
                f"serie corrompue : timeframe {candle.timeframe.value} au lieu de {timeframe.value}"
            )
            raise ValueError(msg)
        if previous is not None:
            if candle.open_time == previous.open_time:
                msg = f"serie corrompue : open_time duplique ({candle.open_time})"
                raise ValueError(msg)
            if candle.open_time < previous.close_time:
                msg = (
                    "serie corrompue : chevauchement entre "
                    f"{previous.open_time} et {candle.open_time}"
                )
                raise ValueError(msg)
        previous = candle

    return kept
