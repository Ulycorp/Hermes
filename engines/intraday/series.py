"""Decoupage temporel des series intraday (plan sections 9.2 a 9.4).

Trois conventions, posees ici une fois pour toutes parce qu'elles decident
silencieusement de la valeur d'un PDH ou d'un range :

1. **La barriere anti look-ahead n'est pas reimplementee.** Toute serie passe
   par `prepare_series` du Technical Engine : bougies cloturees uniquement, et
   `close_time <= as_of`. Le timeframe est deduit de la serie, ce qui laisse
   `prepare_series` refuser une serie heterogene au lieu de la trier.
2. **Une bougie appartient a la fenetre de son ouverture.** Une bougie H1
   ouverte a 07h30 et cloturee a 08h30 appartient au range asiatique
   (01h-08h) : la decouper serait inventer un prix intermediaire. Cette
   frontiere doit etre connue pour interpreter un PDH.
3. **Une session commence a la derniere bascule de session.** Les instants
   candidats viennent de la configuration du calendrier, mais l'identite de
   la session vient toujours de `TradingCalendarService.current_session` :
   ce module propose des bornes, il ne redefinit jamais les sessions.
"""

from collections.abc import Sequence
from datetime import date, datetime
from itertools import pairwise

from domain.models import Candle, Pair
from engines.calendar import SessionWindow, TradingCalendarService
from engines.technical import prepare_series


def prepared(candles: Sequence[Candle], *, pair: Pair, as_of: datetime) -> list[Candle]:
    """Serie triee, validee et coupee a `as_of`.

    Le timeframe est celui de la premiere bougie : `prepare_series` leve si
    une autre en porte un different, ce qui transforme un melange de series
    en erreur explicite plutot qu'en carte fausse.
    """
    if not candles:
        return []
    return prepare_series(
        list(candles),
        pair=pair,
        timeframe=candles[0].timeframe,
        as_of=as_of,
    )


def slice_between(
    candles: Sequence[Candle], *, start: datetime, end: datetime
) -> tuple[Candle, ...]:
    """Bougies ouvertes dans `[start, end[` (convention 2 du module)."""
    return tuple(candle for candle in candles if start <= candle.open_time < end)


def window_bounds(
    trading_date: date, window: SessionWindow, *, calendar: TradingCalendarService
) -> tuple[datetime, datetime]:
    """Bornes UTC d'une fenetre locale, via le calendrier et lui seul."""
    return (
        calendar.at_local(trading_date, window.start),
        calendar.at_local(trading_date, window.end),
    )


def is_within_window(
    at: datetime, trading_date: date, window: SessionWindow, *, calendar: TradingCalendarService
) -> bool:
    """`at` est-il dans la fenetre locale du jour ? Debut inclus, fin exclue."""
    start, end = window_bounds(trading_date, window, calendar=calendar)
    return start <= at < end


def _session_marks(trading_date: date, *, calendar: TradingCalendarService) -> tuple[datetime, ...]:
    """Instants ou la session peut basculer, bornes de journee comprises.

    Les heures viennent de la configuration du calendrier : si celle-ci
    change, les bascules suivent. Aucune heure n'est ecrite ici.
    """
    config = calendar.config
    day_start, day_end = calendar.trading_day_bounds(trading_date)
    locals_ = (
        config.europe_window.start,
        config.liquidity_overlap.start,
        config.liquidity_overlap.end,
        config.americas_window.end,
    )
    marks = {day_start, day_end}
    marks.update(calendar.at_local(trading_date, moment) for moment in locals_)
    return tuple(sorted(mark for mark in marks if day_start <= mark <= day_end))


def session_bounds(at: datetime, *, calendar: TradingCalendarService) -> tuple[datetime, datetime]:
    """Bornes `[debut, fin[` de la session contenant `at`.

    Le debut est la derniere bascule de session a `at` ou avant ; la fin est
    la premiere bascule strictement posterieure. Sur une journee sans bascule
    posterieure, la fin est la fin de la journee logique : jamais au-dela.
    """
    trading_date = calendar.trading_day_id(at)
    marks = _session_marks(trading_date, calendar=calendar)

    past = [mark for mark in marks if mark <= at]
    start = past[0] if past else marks[0]
    for previous, mark in pairwise(past):
        if calendar.current_session(mark) is not calendar.current_session(previous):
            start = mark

    end = next((mark for mark in marks if mark > at), marks[-1])
    return (start, end)


__all__ = [
    "is_within_window",
    "prepared",
    "session_bounds",
    "slice_between",
    "window_bounds",
]
