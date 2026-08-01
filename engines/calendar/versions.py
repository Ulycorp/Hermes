"""Versions du calendrier de trading.

Convention du depot : tout changement d'algorithme incremente la version
correspondante. Ici, un deplacement de jalon (entry lock, flat) ou un
changement de definition de la journee logique **est** un changement
d'algorithme : deux journees calculees avec des versions differentes ne sont
pas comparables statistiquement.
"""

from typing import Final

CALENDAR_ENGINE_VERSION: Final = "1.0.0"

ALGORITHM_VERSIONS: Final[dict[str, str]] = {
    "trading_day": "1.0.0",
    "phases": "1.0.0",
    "windows": "1.0.0",
    "blackouts": "1.0.0",
}

#: Version de la routine quotidienne, attachee a chaque `TradingDay`.
ROUTINE_VERSION: Final = "1.0.0"


def algorithm_version(module: str) -> str:
    """Version d'un sous-algorithme, ou celle du moteur a defaut."""
    return ALGORITHM_VERSIONS.get(module, CALENDAR_ENGINE_VERSION)


__all__ = [
    "ALGORITHM_VERSIONS",
    "CALENDAR_ENGINE_VERSION",
    "ROUTINE_VERSION",
    "algorithm_version",
]
