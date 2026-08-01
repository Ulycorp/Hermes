"""Versions des algorithmes du Zone Engine.

Meme discipline qu'en phase 2 (PLAN section 4) : incrementer la version du
module concerne a chaque changement de comportement observable. Deux zones
portant la meme version doivent etre identiques pour les memes entrees.
"""

from typing import Final

ZONE_ENGINE_VERSION: Final = "1.0.0"

ALGORITHM_VERSIONS: Final[dict[str, str]] = {
    "levels": "1.0.0",
    "clustering": "1.0.0",
    "zones": "1.0.0",
    "scoring": "1.0.0",
    "confluence": "1.0.0",
    "obstacles": "1.0.0",
}


def algorithm_version(module: str) -> str:
    """Version d'un module ; leve KeyError si le module est inconnu."""
    return ALGORITHM_VERSIONS[module]
