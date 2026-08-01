"""Obstacle Engine (PLAN section 42) — fonction critique de la phase 3.

    « Cette fonction alimente le Technical Agent et le Risk Engine. »

Elle repond a la verification **obligatoire** de la strategie technique
(section 6) :

    « Existe-t-il une zone structurelle importante entre l'entree et
      l'objectif ? »

et prepare la regle de la section 18 : un TP ne doit pas etre place derriere
la premiere grosse zone opposee.

Ce module ne decide rien. Il ne produit ni TRADE, ni WAIT, ni NO_TRADE :
`suggested_target` est une geometrie (le prix juste avant le premier
obstacle) et les R/R retournes sont informatifs. Le Risk Engine recalculera
toujours le sien (PLAN section 51).
"""

from collections.abc import Sequence
from decimal import Decimal

from domain.enums import Direction
from domain.models import Obstacle, ObstacleReport, Pair, Price, Zone
from engines.technical import reward_risk_ratio
from engines.zones.config import ZoneEngineConfig
from engines.zones.versions import algorithm_version

_VERSION = algorithm_version("obstacles")


def _is_between(zone: Zone, *, lower: Decimal, upper: Decimal) -> bool:
    """La zone intersecte-t-elle le segment ouvert (lower, upper) ?

    Bornes exclues : une zone qui affleure exactement l'entree ou l'objectif
    ne bloque pas le trajet.
    """
    return zone.lower_bound.value < upper and zone.upper_bound.value > lower


def _near_edge(zone: Zone, direction: Direction) -> Decimal:
    """Bord de la zone rencontre en premier depuis l'entree."""
    return zone.lower_bound.value if direction is Direction.LONG else zone.upper_bound.value


def find_obstacles(
    pair: Pair,
    direction: Direction,
    entry: Price,
    target: Price,
    zones: Sequence[Zone],
    *,
    stop: Price | None = None,
    atr: Decimal | None = None,
    config: ZoneEngineConfig,
) -> ObstacleReport:
    """Recherche les zones situees entre l'entree et l'objectif.

    Args:
        direction: LONG (entry < target) ou SHORT (entry > target).
        zones: zones candidates, tous timeframes confondus. Seuls les statuts
            de `config.obstacle_statuses` sont retenus : une zone cassee ou
            expiree ne bloque plus un objectif.
        stop: optionnel ; s'il est fourni, les R/R sont calcules.
        atr: optionnel ; permet d'exprimer les distances en multiples d'ATR
            et de placer la marge devant l'obstacle.

    Raises:
        ValueError: si l'objectif est du mauvais cote de l'entree pour la
            direction demandee (scenario incoherent, on refuse de deviner).
    """
    entry_value = entry.value
    target_value = target.value
    if direction is Direction.LONG and target_value <= entry_value:
        msg = f"scenario LONG incoherent : target {target_value} <= entry {entry_value}"
        raise ValueError(msg)
    if direction is Direction.SHORT and target_value >= entry_value:
        msg = f"scenario SHORT incoherent : target {target_value} >= entry {entry_value}"
        raise ValueError(msg)

    lower = min(entry_value, target_value)
    upper = max(entry_value, target_value)
    allowed = set(config.obstacle_statuses)

    found: list[Obstacle] = []
    for zone in zones:
        if zone.status not in allowed:
            continue
        if not _is_between(zone, lower=lower, upper=upper):
            continue
        edge = _near_edge(zone, direction)
        distance = abs(edge - entry_value)
        found.append(
            Obstacle(
                zone=zone,
                distance=distance,
                distance_atr=distance / atr if atr and atr > 0 else None,
            )
        )

    # Ordre : du plus proche au plus lointain ; departages par score puis
    # identifiant pour un resultat stable.
    found.sort(key=lambda item: (item.distance, -item.zone.score.total, str(item.zone.zone_id)))

    nearest = found[0] if found else None
    strongest = (
        max(found, key=lambda item: (item.zone.score.total, -item.distance)) if found else None
    )

    suggested_target = _suggest_target(
        nearest, direction=direction, entry=entry_value, atr=atr, config=config
    )

    original_rr: Decimal | None = None
    suggested_rr: Decimal | None = None
    if stop is not None:
        original_rr = _safe_rr(entry_value, stop.value, target_value)
        if suggested_target is not None:
            suggested_rr = _safe_rr(entry_value, stop.value, suggested_target.value)

    return ObstacleReport(
        pair=pair,
        direction=direction,
        entry=entry,
        target=target,
        stop=stop,
        atr=atr,
        obstacles=found,
        nearest=nearest,
        strongest=strongest,
        suggested_target=suggested_target,
        original_rr=original_rr,
        suggested_rr=suggested_rr,
        algorithm_version=_VERSION,
    )


def _suggest_target(
    nearest: Obstacle | None,
    *,
    direction: Direction,
    entry: Decimal,
    atr: Decimal | None,
    config: ZoneEngineConfig,
) -> Price | None:
    """Objectif ramene juste avant le premier obstacle (strategie §6 et §18).

    Retourne None si aucun obstacle, ou si l'obstacle ne laisse aucune place
    entre l'entree et lui : il n'existe alors pas d'objectif realiste avant
    la zone, et c'est a Hermes d'en tirer les consequences.
    """
    if nearest is None:
        return None
    margin = atr * config.obstacle_target_buffer_atr if atr and atr > 0 else Decimal(0)
    edge = _near_edge(nearest.zone, direction)
    candidate = edge - margin if direction is Direction.LONG else edge + margin
    if direction is Direction.LONG and candidate <= entry:
        return None
    if direction is Direction.SHORT and candidate >= entry:
        return None
    return Price(candidate)


def _safe_rr(entry: Decimal, stop: Decimal, target: Decimal) -> Decimal | None:
    """R/R informatif ; None si la geometrie est incoherente."""
    try:
        return reward_risk_ratio(entry, stop, target)
    except ValueError:
        return None
