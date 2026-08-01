"""Genere les configurations MCP par role dans `hermes/config/mcp/`.

Chaque role LLM (Hermes et les cinq agents) recoit un fichier `--mcp-config`
listant **exactement** les serveurs que la matrice de permissions lui rend
visibles (phase 6). Combine a `--strict-mcp-config`, le processus ne voit
rien d'autre — premiere couche du moindre privilege (ADR 004).

Les fichiers sont derives du catalogue, jamais ecrits a la main : un droit
elargi passerait par `mcp/`, donc par le diff de `schemas/mcp-tools.json`,
donc par la revue. Le Watcher et l'Execution Gateway n'ont pas de fichier :
ce sont des services Python sans LLM (invariant 3).

Usage :
    python scripts/export_hermes_config.py           # (re)genere
    python scripts/export_hermes_config.py --check   # echoue si desynchronise
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Final

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp.catalogue import CATALOGUE
from mcp.common import Role

CONFIG_DIR: Final = Path(__file__).resolve().parent.parent / "hermes" / "config" / "mcp"

#: Roles incarnes par un LLM — les seuls a recevoir une configuration.
LLM_ROLES: Final[tuple[Role, ...]] = (
    Role.HERMES,
    Role.FUNDAMENTAL_AGENT,
    Role.TECHNICAL_AGENT,
    Role.PORTFOLIO_AGENT,
    Role.REVIEW_AGENT,
    Role.POST_TRADE_AGENT,
)

#: Serveurs non servis sur stdio : broker-read exige le connecteur reel
#: (P5-006) et broker-write n'est jamais servi a un LLM. Les exclure ici est
#: une restriction, jamais un elargissement.
_NOT_SERVED: Final = frozenset({"broker-read", "broker-write"})

#: Serveurs disponibles sur stdio (`scripts/serve_mcp.py`).
SERVABLE: Final = frozenset(
    {"market-data", "macro-data", "technical-analysis", "portfolio", "risk", "experience"}
)


def config_for(role: Role) -> dict[str, Any]:
    servers = sorted({spec.server for spec in CATALOGUE.visible_to(role)} - _NOT_SERVED)
    return {
        "mcpServers": {
            name: {
                "command": "python",
                "args": ["scripts/serve_mcp.py", "--server", name, "--role", role.value],
            }
            for name in servers
        }
    }


def render(role: Role) -> str:
    return json.dumps(config_for(role), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def outdated() -> list[str]:
    stale: list[str] = []
    for role in LLM_ROLES:
        path = CONFIG_DIR / f"{role.value}.json"
        if not path.exists() or path.read_text(encoding="utf-8") != render(role):
            stale.append(role.value)
    return stale


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verifie sans ecrire")
    args = parser.parse_args()

    if args.check:
        stale = outdated()
        if stale:
            print("Configurations MCP desynchronisees :", ", ".join(stale))
            print("Executer : python scripts/export_hermes_config.py")
            return 1
        print(f"{len(LLM_ROLES)} configurations MCP a jour.")
        return 0

    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    for role in LLM_ROLES:
        (CONFIG_DIR / f"{role.value}.json").write_text(render(role), encoding="utf-8")
    print(f"{len(LLM_ROLES)} configurations ecrites dans {CONFIG_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
