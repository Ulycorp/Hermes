"""Versions du moteur fondamental.

Convention du depot : tout changement d'algorithme incremente la version
correspondante. Ici, une demi-vie, un seuil de pricing gap ou une regle de
triangulation modifiee **est** un changement d'algorithme : deux rapports
produits avec des versions differentes ne sont pas comparables, et la
calibration (Brier, compression de confiance) devient fausse si on les melange
dans le meme echantillon.
"""

from typing import Final

FUNDAMENTAL_ENGINE_VERSION: Final = "1.0.0"

ALGORITHM_VERSIONS: Final[dict[str, str]] = {
    "scores": "1.0.0",
    "decay": "1.0.0",
    "bias": "1.0.0",
    "pricing_gap": "1.0.0",
    "triangulation": "1.0.0",
    "liquidity": "1.0.0",
    "safe_haven": "1.0.0",
    "commodity": "1.0.0",
    "china": "1.0.0",
    "calibration": "1.0.0",
    "driver": "1.0.0",
}


def algorithm_version(module: str) -> str:
    """Version d'un sous-algorithme, ou celle du moteur a defaut."""
    return ALGORITHM_VERSIONS.get(module, FUNDAMENTAL_ENGINE_VERSION)


__all__ = [
    "ALGORITHM_VERSIONS",
    "FUNDAMENTAL_ENGINE_VERSION",
    "algorithm_version",
]
