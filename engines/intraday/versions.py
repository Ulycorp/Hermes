"""Versions des algorithmes du moteur intraday.

Meme discipline que les autres moteurs (PLAN section 4) : tout changement de
comportement observable incremente la version du module concerne. Ici, un
changement de definition (frontiere de journee du PDH/PDL, seuil de
penetration d'un sweep, formule du VWAP) rend les statistiques d'avant et
d'apres non comparables — la version est ce qui permet de le voir.
"""

from typing import Final

INTRADAY_ENGINE_VERSION: Final = "1.0.0"

ALGORITHM_VERSIONS: Final[dict[str, str]] = {
    "levels": "1.0.0",
    "vwap": "1.0.0",
    "setups": "1.0.0",
    "stops": "1.0.0",
    "targets": "1.0.0",
}


def algorithm_version(module: str) -> str:
    """Version d'un module ; leve KeyError si le module est inconnu."""
    return ALGORITHM_VERSIONS[module]


__all__ = [
    "ALGORITHM_VERSIONS",
    "INTRADAY_ENGINE_VERSION",
    "algorithm_version",
]
