"""Verrou de la watchlist du jour (plan sections 4.6 et 7.6).

    « La watchlist ne change pas normalement en journee. Une modification est
      autorisee uniquement si un evenement majeur change le driver. »

Le verrou est tout l'interet de l'objet : une watchlist qu'on peut elargir a
midi n'est plus une watchlist, c'est un pretexte. Deux gestes seulement sont
possibles ici, et aucun des deux ne choisit de paire — la selection appartient
a Hermes (section 7.5).

`request_change` **exige une justification**. C'est la traduction executable de
ROUTINE-006 : la contrainte n'est pas « eviter de changer », c'est « ne pas
pouvoir changer sans dire pourquoi ». Le contrat `DailyWatchlist` refuse deja
un `changed_at` sans `change_reason` ; cette fonction refuse plus tot, avec un
message utilisable.

Les deux fonctions sont pures : l'instant est un parametre, et la watchlist
rendue est une nouvelle version revalidee — jamais une mutation en place.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from domain.models import DailyWatchlist, WatchlistEntry
from infrastructure.logging import get_logger

_logger = get_logger("morning-brief.watchlist")


def lock_watchlist(watchlist: DailyWatchlist, *, at: datetime) -> DailyWatchlist:
    """Verrouille la watchlist du jour (section 7.6).

    Idempotent : verrouiller une watchlist deja verrouillee la rend
    inchangee, `locked_at` compris. Repousser l'heure de verrouillage a
    chaque appel effacerait la trace du moment ou la journee a ete arretee,
    qui est justement ce que la revue du soir vient relire.
    """
    if watchlist.is_locked:
        return watchlist
    locked = _rebuild(watchlist, at=at, updates={"locked_at": at})
    _logger.info(
        "watchlist verrouillee",
        trading_date=watchlist.trading_date.isoformat(),
        pairs=[str(entry.pair) for entry in locked.entries],
    )
    return locked


def request_change(
    watchlist: DailyWatchlist,
    *,
    reason: str,
    at: datetime,
    entries: Sequence[WatchlistEntry] | None = None,
) -> DailyWatchlist:
    """Enregistre une modification justifiee de la watchlist (section 7.6).

    Leve `ValueError` si le motif est vide : une watchlist qui change sans
    raison enregistree rend la journee inanalysable le soir, et c'est
    exactement la porte que ROUTINE-006 ferme.

    `entries` remplace les paires retenues quand Hermes en a choisi de
    nouvelles ; absent, la demande est enregistree sans toucher a la liste —
    la justification et l'horodatage suffisent a rendre le changement de
    contexte visible.
    """
    if not reason.strip():
        msg = (
            "modification de watchlist refusee : une justification est "
            "obligatoire (section 7.6, ROUTINE-006)"
        )
        raise ValueError(msg)

    updates: dict[str, Any] = {"change_reason": reason, "changed_at": at}
    if entries is not None:
        updates["entries"] = tuple(entries)
    changed = _rebuild(watchlist, at=at, updates=updates)
    _logger.warning(
        "watchlist modifiee en journee",
        trading_date=watchlist.trading_date.isoformat(),
        locked=watchlist.is_locked,
        reason=reason,
        pairs=[str(entry.pair) for entry in changed.entries],
    )
    return changed


def _rebuild(watchlist: DailyWatchlist, *, at: datetime, updates: dict[str, Any]) -> DailyWatchlist:
    """Reconstruit la watchlist en **rejouant tous ses validateurs**.

    `model_copy` ne revalide rien : une liste de sept paires ou des rangs
    troues y passeraient sans bruit, et les bornes de la section 4.6
    cesseraient d'etre une garantie.
    """
    data = watchlist.model_dump()
    data.update(updates)
    data["updated_at"] = at
    data["version"] = watchlist.version + 1
    return DailyWatchlist.model_validate(data)


__all__ = ["lock_watchlist", "request_change"]
