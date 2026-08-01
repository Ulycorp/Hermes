"""Catalogue global des outils MCP.

Aggrege les declarations des sept serveurs sans en instancier aucun : le
catalogue se lit sans base de donnees, sans broker et sans effet de bord.
C'est ce qui permet de l'exporter (`schemas/mcp-tools.json`) et de le
verifier en CI — une permission qui change devient un diff en revue.

Le module ne fait qu'assembler : les permissions vivent dans le `ToolSpec` de
chaque serveur, au plus pres de l'outil qu'elles protegent. C'est pourquoi
l'ajout des outils du day trading (plan section 15.7) n'a rien change ici —
un outil declare sur son serveur entre dans le catalogue par construction, et
un outil qu'on oublierait d'y declarer n'existerait tout simplement pas.
"""

from typing import Any, Final

from mcp.broker.read import TOOLS as BROKER_READ_TOOLS
from mcp.broker.write import TOOLS as BROKER_WRITE_TOOLS
from mcp.common import AccessLevel, Role, ToolRegistry, ToolSpec
from mcp.experience.server import TOOLS as EXPERIENCE_TOOLS
from mcp.macro_data.server import TOOLS as MACRO_DATA_TOOLS
from mcp.market_data.server import TOOLS as MARKET_DATA_TOOLS
from mcp.portfolio.server import TOOLS as PORTFOLIO_TOOLS
from mcp.risk.server import TOOLS as RISK_TOOLS
from mcp.technical_analysis.server import TOOLS as TECHNICAL_TOOLS
from mcp.versions import MCP_CATALOGUE_VERSION, SERVER_VERSIONS

#: Les six MCP de MASTER section 41, plus `experience` (MASTER section 19,
#: FONCTIONNEMENT section 17 : `find_similar_trades`), le broker etant scinde
#: en read/write comme le permet PLAN section 73. Le septieme domaine suit le
#: principe d'ouverture de MASTER section 8 — « MCP separes par domaine » —
#: plutot que d'allonger la liste figee du §8.4.
ALL_TOOLS: Final[tuple[ToolSpec, ...]] = (
    *MARKET_DATA_TOOLS,
    *MACRO_DATA_TOOLS,
    *TECHNICAL_TOOLS,
    *PORTFOLIO_TOOLS,
    *RISK_TOOLS,
    *EXPERIENCE_TOOLS,
    *BROKER_READ_TOOLS,
    *BROKER_WRITE_TOOLS,
)

CATALOGUE: Final[ToolRegistry] = ToolRegistry(ALL_TOOLS)

SERVER_NAMES: Final[tuple[str, ...]] = (
    "market-data",
    "macro-data",
    "technical-analysis",
    "portfolio",
    "risk",
    "experience",
    "broker-read",
    "broker-write",
)


def tools_by_server() -> dict[str, tuple[ToolSpec, ...]]:
    return {server: CATALOGUE.for_server(server) for server in SERVER_NAMES}


def permission_matrix() -> dict[str, list[str]]:
    """Outils accessibles par role, en noms qualifies et tries.

    Vue directe du critere de sortie de MASTER section 41 : « chaque role ne
    voit que les outils necessaires ».
    """
    return {
        role.value: [spec.qualified_name for spec in CATALOGUE.visible_to(role)] for role in Role
    }


def write_tools() -> tuple[ToolSpec, ...]:
    """Tous les outils d'ecriture du systeme, tous serveurs confondus."""
    return tuple(spec for spec in CATALOGUE if spec.access is AccessLevel.WRITE)


def export() -> dict[str, Any]:
    """Document exportable du catalogue (schemas, permissions, versions)."""
    return {
        "catalogue_version": MCP_CATALOGUE_VERSION,
        "server_versions": dict(sorted(SERVER_VERSIONS.items())),
        "servers": list(SERVER_NAMES),
        "permission_matrix": permission_matrix(),
        "tools": CATALOGUE.describe(),
    }
