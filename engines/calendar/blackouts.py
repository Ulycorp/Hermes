"""Fenetres de silence autour des publications (plan section 10).

    « Hermes ne trade jamais le spike. »

Le blackout est un **hard gate** : si une paire contient une devise concernee
par un evenement en cours de fenetre, l'entree est refusee, « meme si le setup
est parfait » (section 10.3). C'est la seule regle du systeme qui prime sur un
score de qualite maximal.

Deux precisions qui font toute la difference a l'usage :

1. Le blackout se calcule depuis le `scheduled_at_utc` **reel** du calendrier,
   jamais depuis l'horaire « typique » d'un tableau. Une publication decalee
   de trente minutes rendrait un tableau statique faux exactement au moment ou
   il compte.
2. Un evenement sans politique connue n'est pas ignore : il retombe sur la
   politique de son tier (`FALLBACK_BLACKOUT`). Couvrir un evenement inconnu
   coute une fenetre d'inaction ; ne pas le couvrir coute un spike.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from domain.enums import EventTier
from domain.models import Pair
from engines.calendar.config import TradingCalendarConfig


@dataclass(frozen=True, slots=True)
class ScheduledEvent:
    """Publication macro datee, telle que le calendrier la fournit.

    `category` est la cle de politique (`US_TIER_1`, `ECB`, `FOMC`...) et
    `currency` la devise impactee. Les deux sont necessaires : la politique
    dit *combien de temps*, la devise dit *sur quelles paires*.
    """

    event_id: str
    currency: str
    category: str
    tier: str
    scheduled_at_utc: datetime


@dataclass(frozen=True, slots=True)
class BlackoutWindow:
    """Fenetre de silence effective d'un evenement."""

    event_id: str
    currency: str
    category: str
    starts_at: datetime
    ends_at: datetime

    def contains(self, at: datetime) -> bool:
        return self.starts_at <= at < self.ends_at


def blackout_window(
    event: ScheduledEvent, *, config: TradingCalendarConfig
) -> BlackoutWindow | None:
    """Fenetre de silence d'un evenement, `None` si aucune politique.

    `None` signifie « cet evenement ne justifie pas de silence » (tier 3),
    pas « on ne sait pas » : un tier inconnu retombe sur le tier 1.
    """
    try:
        tier = EventTier(event.tier)
    except ValueError:
        tier = EventTier.TIER_1
    policy = config.blackout_for(event.category, tier)
    if policy is None:
        return None
    return BlackoutWindow(
        event_id=event.event_id,
        currency=event.currency.upper(),
        category=event.category.upper(),
        starts_at=event.scheduled_at_utc - timedelta(minutes=policy.pre_minutes),
        ends_at=event.scheduled_at_utc + timedelta(minutes=policy.post_minutes),
    )


def active_blackouts(
    pair: Pair,
    at: datetime,
    events: Sequence[ScheduledEvent],
    *,
    config: TradingCalendarConfig,
) -> tuple[BlackoutWindow, ...]:
    """Fenetres de silence en cours qui touchent cette paire."""
    currencies = {pair.base, pair.quote}
    found = []
    for event in events:
        window = blackout_window(event, config=config)
        if window is not None and window.currency in currencies and window.contains(at):
            found.append(window)
    return tuple(sorted(found, key=lambda w: w.ends_at))


def is_blacked_out(
    pair: Pair,
    at: datetime,
    events: Sequence[ScheduledEvent],
    *,
    config: TradingCalendarConfig,
) -> bool:
    """Hard gate de la section 10.3."""
    return bool(active_blackouts(pair, at, events, config=config))


def next_blackout(
    pair: Pair,
    at: datetime,
    events: Sequence[ScheduledEvent],
    *,
    config: TradingCalendarConfig,
) -> BlackoutWindow | None:
    """Prochaine fenetre de silence a venir sur cette paire.

    Sert au champ `blackout_distance` du post-trade : un trade ouvert huit
    minutes avant un blackout n'a pas la meme qualite d'execution qu'un trade
    ouvert dans une fenetre degagee, meme si les deux sont autorises.
    """
    currencies = {pair.base, pair.quote}
    upcoming = [
        window
        for event in events
        if (window := blackout_window(event, config=config)) is not None
        and window.currency in currencies
        and window.starts_at > at
    ]
    return min(upcoming, key=lambda w: w.starts_at) if upcoming else None


def time_to_next_blackout(
    pair: Pair,
    at: datetime,
    events: Sequence[ScheduledEvent],
    *,
    config: TradingCalendarConfig,
) -> timedelta | None:
    window = next_blackout(pair, at, events, config=config)
    return window.starts_at - at if window is not None else None


__all__ = [
    "BlackoutWindow",
    "ScheduledEvent",
    "active_blackouts",
    "blackout_window",
    "is_blacked_out",
    "next_blackout",
    "time_to_next_blackout",
]
