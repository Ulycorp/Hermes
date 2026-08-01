"""Journee logique de trading (plan section 3.4).

    « 23h00 Paris J-1 -> 22h59:59 Paris J »

C'est la definition qui remplace la date UTC brute partout : compteurs du
Risk Engine, statistiques, journal, deduplication d'evenements. Elle est
ancree sur l'heure de Paris, donc elle **respire avec l'heure d'ete** — une
journee de trading dure 23 heures au passage a l'heure d'ete et 25 heures au
retour, et c'est correct : la cloture de New York suit l'heure locale
americaine, pas un offset fixe.

Deux pieges que ce module evite explicitement :

- **l'heure ambigue.** Le dernier dimanche d'octobre, 02h30 Paris existe deux
  fois. `zoneinfo` resout par `fold=0` (premiere occurrence) ; on ne s'appuie
  jamais sur ce comportement pour un jalon metier, tous places hors de la
  plage de bascule (01h-04h) sauf la sentinelle asiatique, qui n'a aucun
  jalon a la seconde pres ;
- **l'heure inexistante.** Le dernier dimanche de mars, 02h30 Paris n'existe
  pas. `at_local` remonte donc l'instant reel via un aller-retour UTC plutot
  que de faire confiance a une construction naive.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from engines.calendar.config import TradingCalendarConfig

#: Nombre de jours explores de part et d'autre pour retrouver la journee
#: logique. Deux suffisent largement : le reset est a moins de 24 h.
_SEARCH_SPAN = 2

#: Fermetures consecutives tolerees avant de considerer la configuration de
#: jours feries comme fausse (deux semaines).
_MAX_CLOSED_DAYS = 14


def business_zone(config: TradingCalendarConfig) -> ZoneInfo:
    """Fuseau de la place de trading.

    Leve `ZoneInfoNotFoundError` si la base de fuseaux manque — c'est
    volontaire : mieux vaut un demarrage impossible qu'une journee de trading
    calculee sur un fuseau devine. La dependance `tzdata` couvre Windows, qui
    n'embarque aucune base.
    """
    return ZoneInfo(config.business_timezone)


def to_business_time(at: datetime, *, config: TradingCalendarConfig) -> datetime:
    """Convertit un instant en heure de la place (Paris par defaut)."""
    return at.astimezone(business_zone(config))


def at_local(day: date, moment: time, *, config: TradingCalendarConfig) -> datetime:
    """Instant UTC correspondant a une heure locale d'un jour donne.

    Passe par `astimezone(UTC)` plutot que par une soustraction d'offset : sur
    une heure inexistante (bascule de printemps), `zoneinfo` rend l'instant
    reel, tandis qu'un offset fixe rendrait une heure qui n'a pas existe.
    """
    return datetime.combine(day, moment, tzinfo=business_zone(config)).astimezone(UTC)


def trading_day_id(at: datetime, *, config: TradingCalendarConfig) -> date:
    """Journee logique contenant `at`.

    Exemple du document (plan section 3.4) :

        lundi 22h50 Paris -> journee du lundi
        lundi 23h05 Paris -> journee du mardi

    L'implementation compare a l'instant de reset **reel** de chaque jour
    candidat au lieu de decaler l'horloge d'un nombre d'heures fixe : entre le
    samedi et le dimanche du changement d'heure, le decalage n'est pas le
    meme, et un `at - timedelta(hours=...)` se tromperait de journee pendant
    une heure.
    """
    local_day = to_business_time(at, config=config).date()
    for offset in range(_SEARCH_SPAN, -_SEARCH_SPAN - 1, -1):
        candidate = local_day + timedelta(days=offset)
        if at >= at_local(candidate - timedelta(days=1), config.trading_day_reset, config=config):
            return candidate
    # Inatteignable : le reset de J-2 precede necessairement `at`.
    msg = f"journee de trading introuvable pour {at.isoformat()}"  # pragma: no cover
    raise RuntimeError(msg)  # pragma: no cover


def trading_day_bounds(
    trading_date: date, *, config: TradingCalendarConfig
) -> tuple[datetime, datetime]:
    """Bornes UTC d'une journee logique : `[debut, fin[`.

    La fin est l'instant du reset suivant, exclu — le meme instant ouvre la
    journee suivante, sans trou ni recouvrement.
    """
    start = at_local(trading_date - timedelta(days=1), config.trading_day_reset, config=config)
    end = at_local(trading_date, config.trading_day_reset, config=config)
    return (start, end)


def previous_trading_day(trading_date: date, *, config: TradingCalendarConfig) -> date:
    """Journee de trading precedente, week-end saute.

    Le Forex ne cote pas du vendredi 22h au dimanche 22h : le PDH/PDL du lundi
    est donc celui du **vendredi**, pas d'un samedi vide. Un PDH calcule sur
    un samedi rendrait un niveau inexistant que personne ne regarde.
    """
    candidate = trading_date - timedelta(days=1)
    # Borne dure : une configuration de feries erronee ne doit pas produire
    # une boucle infinie dans un service de fond.
    for _ in range(_MAX_CLOSED_DAYS):
        if not is_weekend(candidate) and not is_holiday(candidate, config=config):
            return candidate
        candidate -= timedelta(days=1)
    msg = f"aucun jour ouvre trouve avant {trading_date.isoformat()}"
    raise ValueError(msg)


def is_friday(trading_date: date) -> bool:
    """Vrai le vendredi : entry lock a 17h00 et flat a 21h00."""
    return trading_date.weekday() == 4


def is_weekend(trading_date: date) -> bool:
    return trading_date.weekday() >= 5


def is_holiday(trading_date: date, *, config: TradingCalendarConfig) -> bool:
    return trading_date.isoformat() in config.holidays


def is_trading_day(trading_date: date, *, config: TradingCalendarConfig) -> bool:
    return not is_weekend(trading_date) and not is_holiday(trading_date, config=config)


def entry_lock_at(trading_date: date, *, config: TradingCalendarConfig) -> datetime:
    """Instant a partir duquel plus aucune entree n'est acceptee."""
    moment = config.friday_entry_lock if is_friday(trading_date) else config.global_entry_lock
    return at_local(trading_date, moment, config=config)


def flat_deadline_at(trading_date: date, *, config: TradingCalendarConfig) -> datetime:
    """Instant du flat obligatoire : « tout est ferme, sans exception »."""
    moment = config.friday_flat if is_friday(trading_date) else config.mandatory_flat
    return at_local(trading_date, moment, config=config)


def pre_flat_at(trading_date: date, *, config: TradingCalendarConfig) -> datetime:
    """Instant de la pre-reconciliation qui precede la fermeture."""
    moment = (
        config.friday_pre_flat_reconciliation
        if is_friday(trading_date)
        else config.pre_flat_reconciliation
    )
    return at_local(trading_date, moment, config=config)


def asia_range_bounds(
    trading_date: date, *, config: TradingCalendarConfig
) -> tuple[datetime, datetime]:
    """Bornes UTC du range asiatique (01h00-08h00 Paris), finalise a 08h00."""
    return (
        at_local(trading_date, config.asia_range.start, config=config),
        at_local(trading_date, config.asia_range.end, config=config),
    )


__all__ = [
    "asia_range_bounds",
    "at_local",
    "business_zone",
    "entry_lock_at",
    "flat_deadline_at",
    "is_friday",
    "is_holiday",
    "is_trading_day",
    "is_weekend",
    "pre_flat_at",
    "previous_trading_day",
    "to_business_time",
    "trading_day_bounds",
    "trading_day_id",
]
