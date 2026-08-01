"""Versions des algorithmes du moteur de portefeuille.

Meme discipline que les autres moteurs (PLAN section 4) : toute modification
de comportement observable incremente la version du module concerne.
"""

from typing import Final

PORTFOLIO_ENGINE_VERSION: Final = "1.0.0"

ALGORITHM_VERSIONS: Final[dict[str, str]] = {
    "exposure": "1.0.0",
}


def algorithm_version(module: str) -> str:
    """Version d'un module ; leve KeyError si le module est inconnu."""
    return ALGORITHM_VERSIONS[module]
