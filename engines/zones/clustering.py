"""Regroupement des niveaux proches (PLAN section 38).

Regle volontairement simple, imposee par le document :

    distance(price_a, price_b) <= k x ATR

« Eviter un algorithme ML complexe au debut. »

Le regroupement par proximite souffre d'un effet de chaine : une suite de
niveaux espaces chacun de moins de `k x ATR` fusionnerait en une seule zone
arbitrairement large. `max_width_atr` borne l'etendue d'un cluster ; au-dela,
un nouveau cluster demarre. Le decoupage reste deterministe car les niveaux
sont parcourus dans l'ordre canonique des prix croissants.
"""

from collections.abc import Sequence
from decimal import Decimal

from domain.models import CandidateLevel
from engines.zones.config import ClusterConfig


def cluster_levels(
    levels: Sequence[CandidateLevel],
    *,
    atr: Decimal,
    config: ClusterConfig,
) -> list[list[CandidateLevel]]:
    """Regroupe les niveaux en clusters de prix.

    Args:
        levels: niveaux tries par prix croissant (`extract_levels` le garantit).
        atr: ATR de reference du timeframe, strictement positif.
        config: distance de fusion et largeur maximale.

    Returns:
        Clusters non vides, ordonnes par prix croissant. Chaque cluster
        conserve l'ordre canonique de ses niveaux.

    Raises:
        ValueError: si l'ATR n'est pas strictement positif (sans ATR, la
            distance de fusion n'a pas de sens : on refuse de deviner).
    """
    if atr <= 0:
        msg = f"ATR invalide pour le clustering : {atr}"
        raise ValueError(msg)
    if not levels:
        return []

    ordered = sorted(levels, key=lambda level: (level.price.value, level.at, level.origin.value))
    merge_distance = atr * config.merge_distance_atr
    max_width = atr * config.max_width_atr

    clusters: list[list[CandidateLevel]] = []
    current: list[CandidateLevel] = [ordered[0]]
    cluster_low = ordered[0].price.value
    previous_price = ordered[0].price.value

    for level in ordered[1:]:
        price = level.price.value
        near_enough = price - previous_price <= merge_distance
        still_narrow = price - cluster_low <= max_width
        if near_enough and still_narrow:
            current.append(level)
        else:
            clusters.append(current)
            current = [level]
            cluster_low = price
        previous_price = price

    clusters.append(current)
    return clusters
