"""Regle FOMC (plan section 10.7).

    Apres 19h00 Paris : aucune nouvelle entree USD.
    20h00 : decision et observation.
    20h30 : conference de presse et analyse textuelle.
    21h00 : reanalyse.

    Comportement initial :
        pas d'execution FOMC le meme soir
        integration au brief du lendemain

Le FOMC tombe apres la fermeture des fenetres europeennes, dans une seance
americaine ou le systeme n'a plus le temps de laisser vivre un trade avant le
flat obligatoire. Le verrou de 19h00 n'est donc pas une prudence de plus :
c'est la reconnaissance qu'une decision de banque centrale se lit le lendemain
matin, pas dans les vingt minutes qui suivent le communique.

Aucune heure de Paris n'est calculee ici : toutes les conversions passent par
`TradingCalendarService` (critere de fin de la section 3.10).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

from domain.models import Pair
from engines.calendar import TradingCalendarService
from engines.postnews.config import DEFAULT_POSTNEWS_CONFIG, PostNewsEngineConfig

#: Devise concernee par la regle : le FOMC ne verrouille que l'USD.
FOMC_CURRENCY = "USD"

#: Identifiants des jalons de la soiree FOMC.
FOMC_USD_ENTRY_LOCK = "USD_ENTRY_LOCK"
FOMC_DECISION = "DECISION"
FOMC_PRESS_CONFERENCE = "PRESS_CONFERENCE"
FOMC_REANALYSIS = "REANALYSIS"


@dataclass(frozen=True, slots=True)
class FomcMilestone:
    """Jalon date de la soiree FOMC, en UTC."""

    name: str
    at: datetime
    description: str


def fomc_usd_entry_lock_at(trading_date: date, *, calendar: TradingCalendarService) -> datetime:
    """Instant a partir duquel aucune entree USD n'est acceptee un jour FOMC."""
    return calendar.at_local(trading_date, calendar.config.fomc_usd_entry_lock)


def fomc_milestones(
    trading_date: date,
    *,
    calendar: TradingCalendarService,
    config: PostNewsEngineConfig = DEFAULT_POSTNEWS_CONFIG,
) -> tuple[FomcMilestone, ...]:
    """Les quatre jalons de la soiree, dans l'ordre chronologique."""
    return (
        FomcMilestone(
            name=FOMC_USD_ENTRY_LOCK,
            at=fomc_usd_entry_lock_at(trading_date, calendar=calendar),
            description="aucune nouvelle entree USD",
        ),
        FomcMilestone(
            name=FOMC_DECISION,
            at=calendar.at_local(trading_date, config.fomc_decision_local),
            description="decision et observation",
        ),
        FomcMilestone(
            name=FOMC_PRESS_CONFERENCE,
            at=calendar.at_local(trading_date, config.fomc_press_conference_local),
            description="conference de presse et analyse textuelle",
        ),
        FomcMilestone(
            name=FOMC_REANALYSIS,
            at=calendar.at_local(trading_date, config.fomc_reanalysis_local),
            description="reanalyse",
        ),
    )


def fomc_entry_allowed(
    *,
    at: datetime,
    pair: Pair,
    is_fomc_day: bool,
    calendar: TradingCalendarService,
    config: PostNewsEngineConfig = DEFAULT_POSTNEWS_CONFIG,
) -> bool:
    """Une nouvelle entree est-elle encore permise sur cette paire ?

    Ne juge que la regle FOMC. Les fenetres de la paire, le verrou d'entree
    global de 21h30 et le flat obligatoire restent l'affaire du calendrier :
    une reponse `True` ici ne vaut pas autorisation d'entrer.

    `is_fomc_day` vient du calendrier des evenements, jamais d'une deduction
    de date : les reunions ne suivent aucune regle de calendrier reguliere.
    """
    if not is_fomc_day or FOMC_CURRENCY not in pair.currencies:
        return True
    trading_date = calendar.trading_day_id(at)
    if at < fomc_usd_entry_lock_at(trading_date, calendar=calendar):
        return True
    if not calendar.config.fomc_same_day_execution:
        return False
    # Configuration explicitement relachee : l'entree ne redevient possible
    # qu'apres la reanalyse de 21h00, jamais entre la decision et elle.
    return at >= calendar.at_local(trading_date, config.fomc_reanalysis_local)


def fomc_execution_deferred(*, calendar: TradingCalendarService) -> bool:
    """La decision FOMC est-elle reportee au brief du lendemain ?

    Rend le comportement initial du document explicite et interrogeable,
    plutot que de le laisser implicite dans un `if` d'autorisation.
    """
    return not calendar.config.fomc_same_day_execution


def fomc_affected_pairs(pairs: Sequence[Pair]) -> tuple[Pair, ...]:
    """Sous-ensemble des paires que le verrou FOMC concerne."""
    return tuple(pair for pair in pairs if FOMC_CURRENCY in pair.currencies)


__all__ = [
    "FOMC_CURRENCY",
    "FOMC_DECISION",
    "FOMC_PRESS_CONFERENCE",
    "FOMC_REANALYSIS",
    "FOMC_USD_ENTRY_LOCK",
    "FomcMilestone",
    "fomc_affected_pairs",
    "fomc_entry_allowed",
    "fomc_execution_deferred",
    "fomc_milestones",
    "fomc_usd_entry_lock_at",
]
