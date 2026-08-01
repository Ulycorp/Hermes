"""Transport stdio MCP (phase 7 — ferme P6-006).

Le protocole se teste message par message, sans processus : `StdioSession`
est independante de la boucle d'entrees/sorties.
"""

import json

from mcp.catalogue import CATALOGUE
from mcp.common import PROTOCOL_VERSION, Role, StdioSession
from tests.fixtures.mcp import build_harness


async def make_session(role: Role = Role.HERMES) -> StdioSession:
    harness = await build_harness()
    return StdioSession(harness.server("market-data"), role=role)


class TestHandshake:
    async def test_initialize_answers_with_server_identity(self) -> None:
        session = await make_session()

        response = await session.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": PROTOCOL_VERSION},
            }
        )

        assert response is not None
        assert response["result"]["serverInfo"]["name"] == "market-data"
        assert response["result"]["protocolVersion"] == PROTOCOL_VERSION
        assert response["result"]["capabilities"] == {"tools": {}}

    async def test_the_client_protocol_version_is_echoed(self) -> None:
        session = await make_session()

        response = await session.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26"},
            }
        )

        assert response is not None
        assert response["result"]["protocolVersion"] == "2025-03-26"

    async def test_the_initialized_notification_gets_no_response(self) -> None:
        session = await make_session()

        response = await session.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})

        assert response is None

    async def test_ping_answers_empty(self) -> None:
        session = await make_session()

        response = await session.handle({"jsonrpc": "2.0", "id": 7, "method": "ping"})

        assert response == {"jsonrpc": "2.0", "id": 7, "result": {}}


class TestTools:
    async def test_tools_list_is_filtered_by_the_fixed_role(self) -> None:
        hermes = await make_session(Role.HERMES)
        gateway = await make_session(Role.EXECUTION_GATEWAY)

        seen_by_hermes = await hermes.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        seen_by_gateway = await gateway.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})

        # Le nombre exact suit le catalogue : le figer ici le ferait mentir a
        # chaque outil ajoute. Ce qui compte est que la vue soit celle du
        # serveur pour ce role, et rien d'autre.
        assert seen_by_hermes is not None
        assert {tool["name"] for tool in seen_by_hermes["result"]["tools"]} == {
            spec.name for spec in CATALOGUE.for_server("market-data")
        }
        # Le Gateway ne voit aucun outil market-data (moindre privilege).
        assert seen_by_gateway is not None
        assert seen_by_gateway["result"]["tools"] == []

    async def test_tools_call_round_trips(self) -> None:
        session = await make_session()

        response = await session.handle(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "get_session",
                    "arguments": {"at": "2026-08-03T13:00:00Z"},
                },
            }
        )

        assert response is not None
        result = response["result"]
        assert result["isError"] is False
        assert result["structuredContent"]["market_open"] is True

    async def test_a_tool_refusal_is_a_result_not_a_protocol_error(self) -> None:
        session = await make_session()

        response = await session.handle(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "get_spread", "arguments": {"pair": "EUR_USD"}},
            }
        )

        assert response is not None
        assert "error" not in response
        assert response["result"]["isError"] is True
        assert response["result"]["structuredContent"]["code"] == "SOURCE_UNAVAILABLE"

    async def test_a_denied_role_gets_permission_denied(self) -> None:
        session = await make_session(Role.EXECUTION_GATEWAY)

        response = await session.handle(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "get_quote", "arguments": {"pair": "EUR_USD"}},
            }
        )

        assert response is not None
        assert response["result"]["structuredContent"]["code"] == "PERMISSION_DENIED"


class TestProtocolErrors:
    async def test_an_unknown_method_is_a_json_rpc_error(self) -> None:
        session = await make_session()

        response = await session.handle({"jsonrpc": "2.0", "id": 5, "method": "resources/list"})

        assert response is not None
        assert response["error"]["code"] == -32601

    async def test_invalid_json_becomes_a_parse_error(self) -> None:
        session = await make_session()

        raw = await session.handle_line("pas du json")

        assert raw is not None
        assert json.loads(raw)["error"]["code"] == -32700

    async def test_an_unknown_notification_is_silently_ignored(self) -> None:
        session = await make_session()

        response = await session.handle({"jsonrpc": "2.0", "method": "quelconque/notif"})

        assert response is None
