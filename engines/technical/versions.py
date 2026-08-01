"""Versions des algorithmes du Technical Engine.

PLAN section 4 : chaque resultat critique porte un `algorithm_version`.
Incrementer la version du module concerne a **chaque** changement de
comportement observable, meme mineur : deux resultats portant la meme version
doivent etre identiques pour les memes entrees.
"""

from typing import Final

ENGINE_VERSION: Final = "1.0.0"

ALGORITHM_VERSIONS: Final[dict[str, str]] = {
    "indicators": "1.0.0",
    "swings": "1.0.0",
    "dow": "1.0.0",
    "candlesticks": "1.0.0",
    "confirmation": "1.0.0",
    "volatility": "1.0.0",
}


def algorithm_version(module: str) -> str:
    """Version d'un module ; leve KeyError si le module est inconnu."""
    return ALGORITHM_VERSIONS[module]
