"""Exporte le catalogue d'outils MCP dans `schemas/mcp-tools.json`.

Meme dispositif que `export_schemas.py` : le code est la source, le fichier
est la vue versionnee. L'interet ici n'est pas seulement documentaire — le
fichier contient la **matrice de permissions**, donc tout elargissement de
droit apparait en diff dans la revue et fait echouer la CI s'il n'est pas
regenere volontairement (MASTER section 41 : « chaque role ne voit que les
outils necessaires »).

Usage :
    python scripts/export_mcp_catalogue.py           # (re)genere le catalogue
    python scripts/export_mcp_catalogue.py --check   # echoue si desynchronise
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Final

from mcp.catalogue import CATALOGUE, export

CATALOGUE_PATH: Final = Path(__file__).resolve().parent.parent / "schemas" / "mcp-tools.json"


def render() -> str:
    """Rend le catalogue de maniere stable (indente, cles triees)."""
    return json.dumps(export(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="verifie que le catalogue est a jour sans rien ecrire",
    )
    args = parser.parse_args()

    rendered = render()
    if args.check:
        if not CATALOGUE_PATH.exists() or CATALOGUE_PATH.read_text(encoding="utf-8") != rendered:
            print("Catalogue MCP desynchronise.")
            print("Executer : python scripts/export_mcp_catalogue.py")
            return 1
        print(f"catalogue MCP a jour : {len(CATALOGUE)} outils.")
        return 0

    CATALOGUE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CATALOGUE_PATH.write_text(rendered, encoding="utf-8")
    print(f"{len(CATALOGUE)} outils ecrits dans {CATALOGUE_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
