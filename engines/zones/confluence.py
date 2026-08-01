"""Confluence multi-timeframes (PLAN section 41).

    « Si deux zones se chevauchent (W1 + D1, D1 + H4), creer une relation de
      confluence. Ne pas necessairement fusionner physiquement les zones de
      timeframes differents. »

Les zones restent donc distinctes ; seule une relation est enregistree, dans
les deux sens. Le taux de recouvrement est rapporte a la **plus etroite** des
deux zones : une petite zone H1 entierement contenue dans une large zone
Daily est en confluence totale (ratio 1), ce qui est le cas metier utile.
"""

from collections.abc import Sequence
from decimal import Decimal

from domain.models import Zone, ZoneConfluence


def overlap_ratio(first: Zone, second: Zone) -> Decimal:
    """Recouvrement rapporte a la largeur de la zone la plus etroite."""
    overlap = first.overlap_with(second)
    if overlap <= 0:
        return Decimal(0)
    narrowest = min(first.width, second.width)
    if narrowest <= 0:
        return Decimal(0)
    return min(Decimal(1), overlap / narrowest)


def link_confluences(zones: Sequence[Zone]) -> list[Zone]:
    """Ajoute les relations de confluence entre timeframes differents.

    Retourne de nouvelles instances (les modeles sont immuables), dans
    l'ordre d'entree. Les relations sont triees par timeframe decroissant
    puis par identifiant, pour un resultat stable.
    """
    links: dict[int, list[ZoneConfluence]] = {index: [] for index in range(len(zones))}

    for i, first in enumerate(zones):
        for j in range(i + 1, len(zones)):
            second = zones[j]
            if first.timeframe is second.timeframe:
                continue
            ratio = overlap_ratio(first, second)
            if ratio <= 0:
                continue
            links[i].append(
                ZoneConfluence(
                    zone_id=second.zone_id, timeframe=second.timeframe, overlap_ratio=ratio
                )
            )
            links[j].append(
                ZoneConfluence(
                    zone_id=first.zone_id, timeframe=first.timeframe, overlap_ratio=ratio
                )
            )

    result: list[Zone] = []
    for index, zone in enumerate(zones):
        related = sorted(
            links[index],
            key=lambda link: (-link.timeframe.duration.total_seconds(), str(link.zone_id)),
        )
        result.append(zone.model_copy(update={"confluence": related}))
    return result
