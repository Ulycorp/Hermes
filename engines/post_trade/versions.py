"""Versions du moteur post-trade.

Meme discipline que les autres moteurs (PLAN section 4) : toute modification
de comportement observable incremente la version. Un rapport post-trade porte
la version qui l'a produit — sans quoi comparer deux rapports separes de
plusieurs mois n'aurait pas de sens.
"""

from typing import Final

#: 1.1.0 : ajout du journal des NO_TRADE et de la revue de plan quotidienne
#: (plan §16.2 et §16.3). Les algorithmes existants sont inchanges — leurs
#: versions individuelles restent donc a 1.0.0.
POST_TRADE_ENGINE_VERSION: Final = "1.1.0"

ALGORITHM_VERSIONS: Final[dict[str, str]] = {
    "timeline": "1.0.0",
    "price_path": "1.0.0",
    "markdown": "1.0.0",
    "no_trade_journal": "1.0.0",
    "plan_review": "1.0.0",
}


def algorithm_version(module: str) -> str:
    """Version d'un module ; leve KeyError si le module est inconnu."""
    return ALGORITHM_VERSIONS[module]
