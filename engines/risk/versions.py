"""Versions des algorithmes du Risk Engine.

Meme discipline que les autres moteurs (PLAN section 4) : toute modification
de comportement observable incremente la version du module concerne.
"""

from typing import Final

RISK_ENGINE_VERSION: Final = "1.1.0"

ALGORITHM_VERSIONS: Final[dict[str, str]] = {
    # 1.1.0 : la journee de trading est celle du calendrier (23h00 Paris) et
    # non plus une heure UTC fixe ; ajout du controle de flat au reset.
    "state": "1.1.0",
    "classifier": "1.0.0",
    "sizing": "1.0.0",
    # 1.1.0 : controles de session et risque final quantifie sur quatre paliers.
    "evaluation": "1.1.0",
    "multipliers": "1.0.0",
    "regulator": "1.0.0",
    "gates": "1.0.0",
}


def algorithm_version(module: str) -> str:
    """Version d'un module ; leve KeyError si le module est inconnu."""
    return ALGORITHM_VERSIONS[module]
