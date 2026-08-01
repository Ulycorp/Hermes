"""Transport stdio des serveurs MCP (JSON-RPC 2.0, delimite par lignes).

C'est le branchement annonce par `mcp/common/protocol.py` et autorise par
l'audit de la phase 0 : Claude Code 2.1.220 charge des serveurs MCP stdio via
`--mcp-config`, et `--strict-mcp-config` en fait la premiere couche du
moindre privilege (ADR 004). Ceci ferme P6-006.

Un processus = un serveur = un role. Le role est fixe au lancement
(`scripts/serve_mcp.py --server X --role Y`) : le client ne peut pas le
negocier, et le serveur applique en plus ses propres permissions
(`ToolSpec.allowed_roles`) — deux couches independantes.

`StdioSession.handle()` est pur vis-a-vis du transport : il prend un message
JSON-RPC et rend la reponse (ou None pour une notification). La boucle
d'entrees/sorties est reduite au minimum et la logique se teste sans
processus.
"""

import asyncio
import json
import sys
from typing import Any

from infrastructure.logging import get_logger
from mcp.common.permissions import Role
from mcp.common.protocol import tools_call, tools_list
from mcp.common.server import MCPServer
from mcp.versions import server_version

_logger = get_logger("mcp.stdio")

#: Version du protocole MCP annoncee par defaut ; si le client en demande une
#: autre, elle est reprise telle quelle (le contrat tools/list + tools/call
#: utilise ici est stable entre les revisions).
PROTOCOL_VERSION = "2024-11-05"

_PARSE_ERROR = -32700
_INVALID_REQUEST = -32600
_METHOD_NOT_FOUND = -32601


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _result(request_id: Any, payload: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": payload}


class StdioSession:
    """Session JSON-RPC d'un serveur MCP pour un role fixe."""

    def __init__(self, server: MCPServer, *, role: Role) -> None:
        self._server = server
        self._role = role

    async def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Traite un message JSON-RPC ; None pour une notification."""
        method = message.get("method")
        request_id = message.get("id")
        is_notification = "id" not in message

        if not isinstance(method, str):
            if is_notification:
                return None
            return _error(request_id, _INVALID_REQUEST, "method absent")

        if method.startswith("notifications/"):
            return None

        params = message.get("params") or {}
        if method == "initialize":
            requested = params.get("protocolVersion", PROTOCOL_VERSION)
            return _result(
                request_id,
                {
                    "protocolVersion": requested,
                    "capabilities": {"tools": {}},
                    "serverInfo": {
                        "name": self._server.name,
                        "version": server_version(self._server.name),
                    },
                },
            )
        if method == "ping":
            return _result(request_id, {})
        if method == "tools/list":
            return _result(request_id, tools_list(self._server, role=self._role))
        if method == "tools/call":
            name = params.get("name", "")
            arguments = params.get("arguments") or {}
            payload = await tools_call(self._server, name, arguments, role=self._role)
            return _result(request_id, payload)

        if is_notification:
            return None
        return _error(request_id, _METHOD_NOT_FOUND, f"methode inconnue : {method}")

    async def handle_line(self, line: str) -> str | None:
        """Traite une ligne brute ; JSON invalide devient une erreur JSON-RPC."""
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            return json.dumps(_error(None, _PARSE_ERROR, "JSON invalide"), ensure_ascii=False)
        response = await self.handle(message)
        return json.dumps(response, ensure_ascii=False) if response is not None else None


async def run_stdio(server: MCPServer, *, role: Role) -> None:
    """Boucle stdio : une ligne = un message JSON-RPC, reponse sur stdout.

    stderr reste libre pour les logs ; stdout ne porte que du JSON-RPC —
    melanger les deux corromprait le canal.
    """
    session = StdioSession(server, role=role)
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)

    _logger.info("serveur MCP stdio demarre", server=server.name, role=role.value)
    while True:
        raw = await reader.readline()
        if not raw:
            break
        line = raw.decode("utf-8").strip()
        if not line:
            continue
        answer = await session.handle_line(line)
        if answer is not None:
            sys.stdout.write(answer + "\n")
            sys.stdout.flush()
    _logger.info("serveur MCP stdio arrete", server=server.name)


__all__ = ["PROTOCOL_VERSION", "StdioSession", "run_stdio"]
