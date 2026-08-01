"""Versions du moteur post-news.

Convention du depot : tout changement d'algorithme incremente sa version. Ici
la machine d'etat compte double — deux plans construits avec des transitions
differentes n'ont pas la meme garantie d'execution, donc leurs statistiques ne
sont pas comparables.
"""

from typing import Final

POSTNEWS_ENGINE_VERSION: Final = "1.0.0"

ALGORITHM_VERSIONS: Final[dict[str, str]] = {
    "state_machine": "1.0.0",
    "reaction": "1.0.0",
    "levels": "1.0.0",
    "fomc": "1.0.0",
}


def algorithm_version(module: str) -> str:
    """Version d'un sous-algorithme, ou celle du moteur a defaut."""
    return ALGORITHM_VERSIONS.get(module, POSTNEWS_ENGINE_VERSION)


__all__ = [
    "ALGORITHM_VERSIONS",
    "POSTNEWS_ENGINE_VERSION",
    "algorithm_version",
]
