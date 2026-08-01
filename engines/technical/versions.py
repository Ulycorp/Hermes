"""Versions des algorithmes du Technical Engine.

PLAN section 4 : chaque resultat critique porte un `algorithm_version`.
Incrementer la version du module concerne a **chaque** changement de
comportement observable, meme mineur : deux resultats portant la meme version
doivent etre identiques pour les memes entrees.
"""

from typing import Final

#: 1.1.0 : ajout de la couche intraday (plan d'enrichissement etape 8) —
#: Quality Score decorrele, gate de regime de range, filtre de stop en
#: ATR(H1), pression temporelle. Les piliers structurels sont inchanges,
#: d'ou un increment mineur : un snapshot 1.0.0 reste comparable a un
#: snapshot 1.1.0 sur ce qu'ils calculent tous les deux.
ENGINE_VERSION: Final = "1.1.0"

ALGORITHM_VERSIONS: Final[dict[str, str]] = {
    "indicators": "1.0.0",
    "swings": "1.0.0",
    "dow": "1.0.0",
    "candlesticks": "1.0.0",
    "confirmation": "1.0.0",
    "volatility": "1.0.0",
    "quality": "1.0.0",
    "regime": "1.0.0",
    "intraday_context": "1.0.0",
    # Le test de plateau rend un verdict nu (section 8.10 impose « version »
    # et « journalisation ») : c'est l'appelant qui journalise, en lisant
    # cette entree — d'ou une version declaree ici sans etre embarquee.
    "sensitivity": "1.0.0",
}


def algorithm_version(module: str) -> str:
    """Version d'un module ; leve KeyError si le module est inconnu."""
    return ALGORITHM_VERSIONS[module]
