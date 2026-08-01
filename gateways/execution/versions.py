"""Versions des algorithmes de l'Execution Gateway."""

from typing import Final

GATEWAY_VERSION: Final = "1.0.0"

ALGORITHM_VERSIONS: Final[dict[str, str]] = {
    "approval": "1.0.0",
    "execution": "1.0.0",
    "reconciliation": "1.0.0",
}


def algorithm_version(module: str) -> str:
    """Version d'un module ; leve KeyError si le module est inconnu."""
    return ALGORITHM_VERSIONS[module]
