"""Chemin de prix d'une position : MAE, MFE, R-multiple (PLAN section 101).

Fonctions pures, `Decimal` uniquement. Le post-trade en depend directement
(« MAE, MFE, time to MAE, time to MFE, time in trade ») et le monitoring les
accumule au fil de l'eau, pour qu'un trade reste analysable meme si les
instantanes intermediaires ont ete purges.

Conventions, choisies une fois et testees :

- **MAE et MFE sont positives ou nulles**, exprimees en unites de cotation.
  Une position qui n'est jamais partie contre soi a `mae = 0` ;
- **le R-multiple est signe** : positif dans le sens du trade. `R` est le
  risque initial `|entree - stop|` ; sans stop connu, il n'y a pas de R et
  la valeur reste `None` plutot que d'etre approximee.
"""

from datetime import datetime
from decimal import Decimal

from domain.enums import Direction
from domain.models import PositionExcursion, Price


def signed_move(entry: Price, mark: Price, direction: Direction) -> Decimal:
    """Mouvement dans le sens du trade : positif = favorable."""
    delta = mark.value - entry.value
    return delta if direction is Direction.LONG else -delta


def r_multiple(
    entry: Price, mark: Price, stop: Price | None, direction: Direction
) -> Decimal | None:
    """Progression en multiples du risque initial ; `None` sans stop."""
    if stop is None:
        return None
    risk = abs(entry.value - stop.value)
    if risk == 0:
        return None
    return signed_move(entry, mark, direction) / risk


def update_excursion(
    current: PositionExcursion,
    *,
    entry: Price,
    mark: Price,
    stop: Price | None,
    direction: Direction,
    at: datetime,
) -> PositionExcursion:
    """Accumule MAE et MFE avec une nouvelle observation.

    Fonction **monotone** : les extremes ne peuvent que croitre. Une
    observation moins extreme que l'historique ne change rien — c'est ce qui
    rend le suivi robuste a un ordre d'arrivee irregulier ou a un rejeu.
    """
    move = signed_move(entry, mark, direction)
    favorable = max(Decimal(0), move)
    adverse = max(Decimal(0), -move)

    risk = abs(entry.value - stop.value) if stop is not None else None
    updates: dict[str, object] = {}

    if adverse > current.mae:
        updates["mae"] = adverse
        updates["mae_at"] = at
        updates["mae_r"] = adverse / risk if risk else None
    if favorable > current.mfe:
        updates["mfe"] = favorable
        updates["mfe_at"] = at
        updates["mfe_r"] = favorable / risk if risk else None

    return current.model_copy(update=updates) if updates else current


def proximity(entry: Price, mark: Price, level: Price | None) -> Decimal | None:
    """Fraction du chemin entree -> niveau deja parcourue (0 a 1+).

    Sert a mesurer l'approche du stop ou de l'objectif. `None` si le niveau
    est inconnu ou confondu avec l'entree.
    """
    if level is None:
        return None
    span = abs(level.value - entry.value)
    if span == 0:
        return None
    travelled = abs(mark.value - entry.value)
    # Le trajet ne compte que s'il va vers le niveau.
    towards = (mark.value - entry.value) * (level.value - entry.value) > 0
    return travelled / span if towards else Decimal(0)


def unrealized_pnl(entry: Price, mark: Price, quantity: Decimal, direction: Direction) -> Decimal:
    """PnL latent en devise de cotation (aucune conversion inventee)."""
    return signed_move(entry, mark, direction) * quantity


__all__ = [
    "proximity",
    "r_multiple",
    "signed_move",
    "unrealized_pnl",
    "update_excursion",
]
