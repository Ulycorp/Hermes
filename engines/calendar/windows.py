"""Fenetres d'entree par paire (plan section 3.7) — hard gates.

    « EUR, GBP, CHF -> 09h00 a 17h30
      USD, CAD      -> 14h00 a 21h30 (sauf blackouts)
      JPY, AUD, NZD -> 01h00 a 09h00 puis 09h00 a 17h00
      Overlap 14h30-17h30 -> tous les groupes »

**Ambiguite tranchee ici** (documentee, configurable). Le document attribue
une fenetre a chaque *devise*, pas a chaque paire. Une paire en croise donc
deux, et il faut choisir entre l'union et l'intersection :

- l'**intersection** est le premier reflexe — n'ouvrir que quand les deux
  devises sont « en saison ». Elle rend `EUR/USD` intradable avant 14h00,
  puisque le dollar n'ouvre qu'a cette heure. Or le setup phare du document
  est la rupture du range asiatique **a l'open de Londres**, sur la fenetre
  09h-11h30 dont la routine dit « devises en jeu : EUR, GBP, CHF, JPY ».
  L'intersection interdirait ce setup sur la paire la plus liquide du monde :
  elle contredit le document ;
- l'**union** suit la lettre du texte (« setups valides » se rapporte a la
  devise) et laisse la session asiatique tradable sur `USD/JPY`, ce que la
  routine prevoit explicitement — avec un risque plafonne a 0,5 % et un setup
  de qualite maximale. La protection contre le spread nocturne vient de la,
  pas de la fenetre.

L'union est donc retenue. `pair_window_mode` permet de basculer sur
l'intersection sans toucher au code, parce que le document ne tranche pas
explicitement et que seule la mesure le fera.

L'overlap Londres/New York est ajoute dans les deux modes : le document le
declare ouvert a tous les groupes, et son interet ne depend pas des devises.
"""

from datetime import date, datetime, time

from domain.models import Pair
from engines.calendar.config import CURRENCY_GROUPS, SessionWindow, TradingCalendarConfig
from engines.calendar.trading_day import (
    at_local,
    entry_lock_at,
    is_trading_day,
    to_business_time,
    trading_day_id,
)


def group_of(currency: str) -> str | None:
    """Groupe horaire d'une devise, `None` si elle n'en a pas.

    Une devise sans groupe n'est jamais tradable par les fenetres. C'est le
    cas des exotiques, deja ecartees par le tier 3 : la double protection est
    voulue, un tier mal renseigne ne doit pas ouvrir une fenetre.
    """
    group = CURRENCY_GROUPS.get(currency.upper())
    return group.value if group is not None else None


def _windows_for_currency(
    currency: str, *, config: TradingCalendarConfig
) -> tuple[SessionWindow, ...]:
    group = CURRENCY_GROUPS.get(currency.upper())
    if group is None:
        return ()
    return config.window_for(group)


def _intersect(
    left: tuple[SessionWindow, ...], right: tuple[SessionWindow, ...]
) -> tuple[SessionWindow, ...]:
    """Intersection de deux ensembles de fenetres, bornes locales."""
    found: list[SessionWindow] = []
    for a in left:
        for b in right:
            start = max(a.start, b.start)
            end = min(a.end, b.end)
            if start < end:
                found.append(SessionWindow(start=start, end=end))
    return _merge(found)


def _merge(windows: list[SessionWindow]) -> tuple[SessionWindow, ...]:
    """Fusionne les fenetres qui se touchent ou se chevauchent."""
    if not windows:
        return ()
    ordered = sorted(windows, key=lambda w: (w.start, w.end))
    merged = [ordered[0]]
    for window in ordered[1:]:
        last = merged[-1]
        if window.start <= last.end:
            merged[-1] = SessionWindow(start=last.start, end=max(last.end, window.end))
        else:
            merged.append(window)
    return tuple(merged)


def entry_windows(pair: Pair, *, config: TradingCalendarConfig) -> tuple[SessionWindow, ...]:
    """Fenetres d'entree locales d'une paire, overlap inclus.

    Rend un tuple vide si l'une des deux devises n'a pas de groupe : la paire
    n'est alors jamais tradable, ce qui est le comportement voulu pour une
    exotique.
    """
    base = _windows_for_currency(pair.base, config=config)
    quote = _windows_for_currency(pair.quote, config=config)
    if not base or not quote:
        return ()
    combined = (
        [*base, *quote] if config.pair_window_mode == "UNION" else list(_intersect(base, quote))
    )
    return _merge([*combined, config.liquidity_overlap])


def allowed_entry_windows(
    pair: Pair, trading_date: date, *, config: TradingCalendarConfig
) -> tuple[tuple[datetime, datetime], ...]:
    """Memes fenetres, en instants UTC d'une journee donnee.

    Les fenetres sont tronquees a l'entry lock du jour : le vendredi, il tombe
    a 17h00 et rend caduque toute la fin de la fenetre americaine. Une fenetre
    entierement posterieure a l'entry lock disparait.
    """
    lock = entry_lock_at(trading_date, config=config)
    bounded: list[tuple[datetime, datetime]] = []
    for window in entry_windows(pair, config=config):
        start = at_local(trading_date, window.start, config=config)
        end = min(at_local(trading_date, window.end, config=config), lock)
        if start < end:
            bounded.append((start, end))
    return tuple(bounded)


def currency_windows(
    currency: str, trading_date: date, *, config: TradingCalendarConfig
) -> tuple[tuple[datetime, datetime], ...]:
    """Fenetres d'une **devise seule**, en instants UTC, tronquees a l'entry lock.

    L'union qui rend une paire tradable ne dit pas *laquelle* de ses deux
    devises est en session. A 09h30, `EUR/USD` est dans l'union parce que
    l'euro est ouvert — le dollar dort encore. Un setup porte par le dollar a
    cette heure emprunterait la legitimite de l'euro.
    """
    lock = entry_lock_at(trading_date, config=config)
    bounded: list[tuple[datetime, datetime]] = []
    for window in _windows_for_currency(currency, config=config):
        start = at_local(trading_date, window.start, config=config)
        end = min(at_local(trading_date, window.end, config=config), lock)
        if start < end:
            bounded.append((start, end))
    return tuple(bounded)


def is_currency_in_session(currency: str, at: datetime, *, config: TradingCalendarConfig) -> bool:
    """La devise est-elle dans sa propre fenetre a cet instant ?

    Sert au controle de coherence du setup : la devise qui **porte le
    mouvement** doit etre en session, sinon le setup s'appuie sur une fenetre
    ouverte par l'autre jambe.

    Une devise sans groupe horaire (exotique) n'est jamais en session : la
    reponse est `False`, jamais une supposition.
    """
    trading_date = trading_day_id(at, config=config)
    return any(
        start <= at < end for start, end in currency_windows(currency, trading_date, config=config)
    )


def is_within_entry_window(pair: Pair, at: datetime, *, config: TradingCalendarConfig) -> bool:
    """Vrai si une nouvelle entree sur cette paire est autorisee a cet instant.

    Ne juge que l'horaire : le blackout, la watchlist, le tier de liquidite et
    le Risk Engine decident ensuite. Un `True` ici n'autorise rien a lui seul.
    """
    trading_date = trading_day_id(at, config=config)
    return any(
        start <= at < end for start, end in allowed_entry_windows(pair, trading_date, config=config)
    )


def next_window_open(pair: Pair, at: datetime, *, config: TradingCalendarConfig) -> datetime | None:
    """Prochaine ouverture de fenetre pour cette paire, sur sept jours.

    Sert au Watcher : inutile de reveiller Hermes sur une paire dont la
    fenetre ne rouvrira que demain matin.
    """
    trading_date = trading_day_id(at, config=config)
    for offset in range(8):
        day = date.fromordinal(trading_date.toordinal() + offset)
        # Un samedi produit des fenetres parfaitement calculees sur un marche
        # qui ne cote pas : sans ce filtre, le vendredi soir designe le samedi
        # matin et le Watcher se reveille deux jours trop tot, sur des donnees
        # figees.
        if not is_trading_day(day, config=config):
            continue
        for start, _end in allowed_entry_windows(pair, day, config=config):
            if start > at:
                return start
    return None


def local_time_of(at: datetime, *, config: TradingCalendarConfig) -> time:
    """Heure locale de la place, pour les journaux et le dashboard."""
    return to_business_time(at, config=config).time()


__all__ = [
    "allowed_entry_windows",
    "currency_windows",
    "entry_windows",
    "group_of",
    "is_currency_in_session",
    "is_within_entry_window",
    "local_time_of",
    "next_window_open",
]
