"""Couture protocolaire : la seule couche a rebrancher sur un transport.

Le reste du paquet `mcp/` ignore totalement comment un outil est appele. Ce
module traduit dans les deux sens entre `MCPServer` et la forme d'echange du
protocole (`tools/list`, `tools/call`) :

    descripteur d'outil : {name, description, inputSchema, outputSchema}
    resultat d'appel    : {content: [...], structuredContent: {...}, isError}

Aucun SDK n'est importe. Le transport reel — stdio, HTTP, SSE — depend du
framework Hermes reellement installe, que l'audit de la phase 0 doit
qualifier avant tout branchement (`docs/architecture/hermes-framework-audit.md`,
backlog P0-003). Interdiction de coder contre une primitive supposee
(MASTER section 53, regle 1) : c'est ici, et nulle part ailleurs, que le
branchement se fera.
"""

import json
from collections.abc import Mapping
from typing import Any

from mcp.common.errors import ToolError
from mcp.common.permissions import Role
from mcp.common.registry import ToolSpec
from mcp.common.server import MCPServer


def tool_descriptor(spec: ToolSpec) -> dict[str, Any]:
    """Descripteur d'un outil, schemas JSON derives des modeles Pydantic."""
    return {
        "name": spec.name,
        "description": spec.description,
        "inputSchema": spec.input_model.model_json_schema(),
        "outputSchema": spec.output_model.model_json_schema(),
    }


def tools_list(server: MCPServer, *, role: Role) -> dict[str, Any]:
    """Reponse a `tools/list` : uniquement les outils visibles par ce role."""
    return {"tools": [tool_descriptor(spec) for spec in server.list_tools(role)]}


async def tools_call(
    server: MCPServer,
    name: str,
    arguments: Mapping[str, Any] | None = None,
    *,
    role: Role,
) -> dict[str, Any]:
    """Reponse a `tools/call`.

    Un echec devient un resultat `isError` portant le code stable, jamais une
    exception traversant le transport : l'appelant doit pouvoir distinguer
    « l'outil a refuse » de « le transport est casse ».
    """
    try:
        result = await server.call_tool(name, arguments, role=role)
    except ToolError as error:
        payload = error.to_payload()
        return {
            "isError": True,
            "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
            "structuredContent": payload,
        }

    structured = result.model_dump(mode="json")
    return {
        "isError": False,
        "content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}],
        "structuredContent": structured,
    }
