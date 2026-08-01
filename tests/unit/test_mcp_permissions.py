"""Permissions MCP (MASTER section 41, PLAN section 74).

Critere de sortie de la phase : « chaque role ne voit que les outils
necessaires », et « le Broker MCP write doit etre inaccessible aux
analystes ».

Les trois tests nommes explicitement par le PLAN section 74 ouvrent le
fichier ; le reste verifie que la propriete tient pour **tous** les roles et
**tous** les outils, pas seulement pour les trois cas cites.
"""

import json
from pathlib import Path

import pytest

from mcp.catalogue import CATALOGUE, SERVER_NAMES, export, permission_matrix, write_tools
from mcp.common import (
    ANALYST_ROLES,
    WRITE_ALLOWED_ROLES,
    WRITE_FORBIDDEN_ROLES,
    AccessLevel,
    Role,
    ToolErrorCode,
    ToolSpec,
    tools_call,
)
from tests.fixtures.mcp import build_harness

CATALOGUE_PATH = Path(__file__).resolve().parents[2] / "schemas" / "mcp-tools.json"

PLACE_ORDER_ARGS = {
    "request": {
        "client_order_id": "hx-test",
        "pair": "EUR_USD",
        "side": "BUY",
        "order_type": "MARKET",
        "quantity": "1000",
        "requested_price": "1.0820",
        "stop": "1.0770",
        "target": "1.0920",
    }
}


class TestPlanSection74:
    """Les trois tests que le PLAN exige nommement."""

    async def test_technical_agent_cannot_place_order(self) -> None:
        harness = await build_harness()
        server = harness.server("broker-write")

        result = await tools_call(
            server, "place_order", PLACE_ORDER_ARGS, role=Role.TECHNICAL_AGENT
        )

        assert result["isError"] is True
        assert result["structuredContent"]["code"] == ToolErrorCode.PERMISSION_DENIED.value
        # L'outil n'est meme pas visible : pas de fuite d'information.
        assert server.list_tools(Role.TECHNICAL_AGENT) == ()

    async def test_fundamental_agent_cannot_close_position(self) -> None:
        harness = await build_harness()
        server = harness.server("broker-write")

        result = await tools_call(
            server, "close_position", {"broker_position_id": "pos-1"}, role=Role.FUNDAMENTAL_AGENT
        )

        assert result["structuredContent"]["code"] == ToolErrorCode.PERMISSION_DENIED.value
        assert server.list_tools(Role.FUNDAMENTAL_AGENT) == ()

    async def test_hermes_cannot_call_raw_broker_write(self) -> None:
        """MASTER section 9 : Hermes decide, l'Execution Gateway execute."""
        harness = await build_harness()
        server = harness.server("broker-write")

        for tool, arguments in (
            ("place_order", PLACE_ORDER_ARGS),
            ("cancel_order", {"broker_order_id": "ord-1"}),
            ("modify_stop", {"broker_position_id": "pos-1", "stop": "1.0800"}),
            ("modify_target", {"broker_position_id": "pos-1", "target": "1.0900"}),
            ("close_position", {"broker_position_id": "pos-1"}),
        ):
            result = await tools_call(server, tool, arguments, role=Role.HERMES)
            assert result["structuredContent"]["code"] == ToolErrorCode.PERMISSION_DENIED.value

        assert server.list_tools(Role.HERMES) == ()


class TestWriteIsolation:
    """L'ecriture broker est structurellement hors d'atteinte des analystes."""

    def test_only_the_execution_gateway_holds_write_tools(self) -> None:
        for spec in write_tools():
            assert spec.allowed_roles == WRITE_ALLOWED_ROLES

    def test_every_write_tool_lives_on_the_broker_write_server(self) -> None:
        assert {spec.server for spec in write_tools()} == {"broker-write"}

    def test_no_forbidden_role_sees_a_single_write_tool(self) -> None:
        for role in WRITE_FORBIDDEN_ROLES:
            visible = CATALOGUE.visible_to(role)
            assert all(spec.access is AccessLevel.READ for spec in visible), role.value

    def test_declaring_a_write_tool_for_an_analyst_fails_at_construction(self) -> None:
        """La regle n'attend pas le premier appel pour se manifester."""
        from mcp.broker.models import ClosePositionCommand
        from mcp.common.ports import BrokerReadPort  # noqa: F401 - lisibilite du test

        for role in ANALYST_ROLES | {Role.HERMES}:
            with pytest.raises(ValueError, match="Execution Gateway"):
                ToolSpec(
                    name="place_order",
                    server="broker-write",
                    description="tentative",
                    access=AccessLevel.WRITE,
                    input_model=ClosePositionCommand,
                    output_model=ClosePositionCommand,
                    allowed_roles=frozenset({role}),
                )

    def test_the_gateway_sees_no_analysis_tool(self) -> None:
        """Moindre privilege dans l'autre sens : le Gateway n'analyse pas."""
        servers = {spec.server for spec in CATALOGUE.visible_to(Role.EXECUTION_GATEWAY)}

        assert servers == {"broker-read", "broker-write"}


class TestLeastPrivilege:
    async def test_analysts_reach_only_their_domain(self) -> None:
        expected = {
            Role.FUNDAMENTAL_AGENT: {"macro-data", "market-data"},
            Role.TECHNICAL_AGENT: {"market-data", "technical-analysis"},
            Role.PORTFOLIO_AGENT: {"broker-read", "market-data", "portfolio", "risk"},
        }
        for role, servers in expected.items():
            assert {spec.server for spec in CATALOGUE.visible_to(role)} == servers

    def test_evaluate_trade_is_reserved_to_hermes(self) -> None:
        """PLAN section 72 : Hermes peut appeler evaluate_trade. Lui seul."""
        spec = CATALOGUE.get("risk", "evaluate_trade")

        assert spec is not None
        assert spec.allowed_roles == frozenset({Role.HERMES})

    def test_no_tool_is_orphaned(self) -> None:
        for spec in CATALOGUE:
            assert spec.allowed_roles, spec.qualified_name

    def test_every_role_has_a_usable_surface(self) -> None:
        matrix = permission_matrix()

        assert set(matrix) == {role.value for role in Role}
        for role, tools in matrix.items():
            assert tools, f"role sans aucun outil : {role}"


class TestCatalogueIntegrity:
    def test_all_seven_servers_are_declared(self) -> None:
        """Les six MCP de MASTER section 41, broker scinde (PLAN section 73)."""
        assert {spec.server for spec in CATALOGUE} == set(SERVER_NAMES)

    def test_tool_names_are_unique_per_server_not_globally(self) -> None:
        """`get_positions` existe cote portefeuille et cote broker : c'est voulu."""
        portfolio = CATALOGUE.get("portfolio", "get_positions")
        broker = CATALOGUE.get("broker-read", "get_positions")

        assert portfolio is not None
        assert broker is not None
        assert portfolio.qualified_name != broker.qualified_name

    def test_exported_catalogue_matches_the_code(self) -> None:
        """Une permission elargie doit apparaitre en diff, pas passer inapercue."""
        on_disk = json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))

        assert on_disk == json.loads(json.dumps(export()))

    def test_every_tool_publishes_valid_json_schemas(self) -> None:
        for spec in CATALOGUE:
            for schema in (
                spec.input_model.model_json_schema(),
                spec.output_model.model_json_schema(),
            ):
                assert schema.get("type") == "object" or "$ref" in schema or "allOf" in schema

    def test_documented_tool_lists_are_covered(self) -> None:
        """Les listes nommees dans MASTER section 8 sont toutes implementees.

        Egalite et non inclusion : un outil qui n'est ni dans MASTER section 8
        ni dans la section 15.7 du plan d'enrichissement est un outil invente,
        et il doit se voir.
        """
        master = {
            "market-data": {
                "get_quote",
                "get_ohlc",
                "get_spread",
                "get_session",
                "get_historical_data",
                "get_market_status",
            },
            "macro-data": {
                "get_economic_calendar",
                "get_release",
                "get_consensus",
                "get_previous",
                "get_actual",
                "get_revision",
                "get_rate_data",
                "get_central_bank_data",
                "get_macro_series",
            },
            "technical-analysis": {
                "get_swings",
                "get_dow_structure",
                "get_zones",
                "get_ema",
                "get_atr",
                "get_rsi",
                "get_bollinger",
                "get_candlestick_patterns",
                "get_confirmation_state",
                "evaluate_setup_metrics",
                "get_indicators",
                "get_technical_snapshot",
            },
            "portfolio": {
                "get_positions",
                "get_orders",
                "get_exposure_by_currency",
                "get_theme_exposure",
                "get_correlations",
                "get_realized_pnl",
                "get_unrealized_pnl",
                "get_daily_state",
                "get_portfolio_snapshot",
            },
            "risk": {
                "evaluate_trade",
                "calculate_position_size",
                "get_daily_risk",
                "get_remaining_budget",
                "get_portfolio_risk",
                "get_trade_slots",
                "get_risk_state",
            },
            "broker-read": {"get_account", "get_positions", "get_orders", "get_fills"},
            "broker-write": {
                "place_order",
                "cancel_order",
                "modify_stop",
                "modify_target",
                "close_position",
            },
        }
        # Ajouts de l'enrichissement day trading (plan section 15.7), plus le
        # serveur `experience` livre en phase 12 (MASTER section 8 ouvre sur
        # « MCP separes par domaine »).
        enrichment = {
            "market-data": {
                "get_session_levels",
                "get_tick_volume",
                "get_session_vwap",
                "get_cross_legs",
                "get_wti_context",
                "get_cnh_context",
            },
            "macro-data": {
                "get_two_year_yield",
                "get_rate_repricing",
                "get_policy_pricing",
                "get_event_calendar",
            },
            "technical-analysis": {
                "get_intraday_map",
                "get_asia_range",
                "get_session_vwap",
                "get_post_news_levels",
                "evaluate_intraday_setup",
            },
            "risk": {
                "get_trading_day_state",
                "get_statistical_regulator",
                "evaluate_session_gate",
            },
            "experience": {"find_similar_trades", "get_trade_features"},
        }
        for server in master.keys() | enrichment.keys():
            expected = master.get(server, set()) | enrichment.get(server, set())
            assert {spec.name for spec in CATALOGUE.for_server(server)} == expected, server

    def test_the_enrichment_added_no_write_tool(self) -> None:
        """Critere de fin de la section 15.8 : aucun nouveau pouvoir d'execution.

        Les dix-neuf outils ajoutes sont tous en lecture. Le seul serveur
        d'ecriture reste `broker-write`, et il n'a pas bouge.
        """
        writers = {spec.qualified_name for spec in write_tools()}

        assert all(name.startswith("broker-write.") for name in writers)
        assert len(writers) == 5
