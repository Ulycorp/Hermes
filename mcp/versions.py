"""Versions du catalogue d'outils MCP.

Meme discipline que les moteurs (PLAN section 4) : toute modification
observable du contrat d'un serveur — outil ajoute, retire, renomme, schema
modifie, permission changee — incremente la version du serveur concerne.

Le catalogue exporte (`schemas/mcp-tools.json`) porte ces versions : une
permission qui change devient un diff visible en revue et en CI.
"""

from typing import Final

MCP_CATALOGUE_VERSION: Final = "1.1.0"

#: Les quatre serveurs a 1.1.0 ont recu les outils du day trading (plan
#: section 15.7) : ajouts en lecture seule, aucun retrait, aucun schema
#: existant modifie — d'ou un increment mineur et non majeur. Le pouvoir
#: d'ecriture reste ou il etait : sur `broker-write`, inchange.
SERVER_VERSIONS: Final[dict[str, str]] = {
    "market-data": "1.1.0",
    "macro-data": "1.1.0",
    "technical-analysis": "1.1.0",
    "portfolio": "1.0.0",
    "risk": "1.1.0",
    "experience": "1.0.0",
    "broker-read": "1.0.0",
    "broker-write": "1.0.0",
}


def server_version(server: str) -> str:
    """Version d'un serveur ; leve KeyError si le serveur est inconnu."""
    return SERVER_VERSIONS[server]
