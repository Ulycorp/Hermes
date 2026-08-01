"""Broker MCP, lecture et ecriture (MASTER section 8.6, PLAN section 73).

« Les outils d'ecriture ne doivent etre accessibles qu'a l'Execution
  Gateway, jamais directement aux analystes. »
"""

from decimal import Decimal

import pytest

from domain.enums import (
    BrokerEnvironment,
    Direction,
    OrderSide,
    OrderStatus,
    OrderType,
    TradingMode,
)
from domain.models import BrokerOrderRequest, BrokerPosition, Money, Pair, Price
from infrastructure.broker import MockBroker, MockBrokerConfig
from mcp.broker import BrokerWriteRefused, build_broker_read_server, build_broker_write_server
from mcp.common import Role, ToolError, ToolErrorCode
from mcp.common.ports import BrokerReadPort
from tests.fixtures.mcp import NOW, PAIR, build_harness, make_settings

D = Decimal

REQUEST = BrokerOrderRequest(
    client_order_id="hx-mcp-1",
    pair=PAIR,
    side=OrderSide.BUY,
    order_type=OrderType.MARKET,
    quantity=D(10000),
    requested_price=Price(D("1.0850")),
    stop=Price(D("1.0800")),
    target=Price(D("1.0950")),
)


class TestReadServer:
    async def test_the_account_is_read_from_the_broker(self) -> None:
        harness = await build_harness()

        account = await harness.server("broker-read").call_tool(
            "get_account", {}, role=Role.PORTFOLIO_AGENT
        )

        assert account.balance.amount == D(100000)

    async def test_positions_declare_their_origin(self) -> None:
        """La verite broker est etiquetee : elle ne se confond pas avec la locale."""
        harness = await build_harness()

        result = await harness.server("broker-read").call_tool(
            "get_positions", {}, role=Role.HERMES
        )

        assert result.broker == "mock"
        assert result.environment == BrokerEnvironment.DEMO.value

    async def test_fills_are_unavailable_rather_than_guessed(self) -> None:
        """Le BrokerAdapter n'a pas cette capacite : inventer serait interdit."""
        harness = await build_harness()

        with pytest.raises(ToolError) as error:
            await harness.server("broker-read").call_tool("get_fills", {}, role=Role.HERMES)

        assert error.value.code is ToolErrorCode.SOURCE_UNAVAILABLE
        assert "P0-004" in error.value.details["reason"]

    def test_the_read_port_has_no_write_capability(self) -> None:
        """Moindre privilege au niveau du typage, pas seulement des permissions."""
        forbidden = {
            "place_order",
            "cancel_order",
            "modify_stop",
            "modify_target",
            "close_position",
        }

        assert set(BrokerReadPort.__protocol_attrs__) & forbidden == set()  # type: ignore[attr-defined]

    async def test_a_broker_failure_never_leaks_its_message(self) -> None:
        harness = await build_harness()
        harness.broker.disconnect()

        with pytest.raises(ToolError) as error:
            await harness.server("broker-read").call_tool("get_account", {}, role=Role.HERMES)

        assert error.value.code is ToolErrorCode.DEPENDENCY_UNAVAILABLE
        assert "BrokerUnavailable" in error.value.message


class TestWriteServer:
    async def test_the_gateway_can_place_an_order(self) -> None:
        harness = await build_harness()

        order = await harness.server("broker-write").call_tool(
            "place_order",
            {"request": REQUEST.model_dump(mode="json")},
            role=Role.EXECUTION_GATEWAY,
        )

        assert order.status is OrderStatus.FILLED
        assert order.client_order_id == "hx-mcp-1"

    async def test_a_broker_refusal_becomes_an_upstream_rejection(self) -> None:
        harness = await build_harness()
        harness.broker.reject_next_orders("MARGIN")

        with pytest.raises(ToolError) as error:
            await harness.server("broker-write").call_tool(
                "place_order",
                {"request": REQUEST.model_dump(mode="json")},
                role=Role.EXECUTION_GATEWAY,
            )

        assert error.value.code is ToolErrorCode.UPSTREAM_REJECTED

    async def test_the_write_server_carries_no_approval_check(self) -> None:
        """La verification du jeton appartient au Gateway, en amont (EXEC-001).

        La dupliquer ici creerait deux implementations d'une meme regle de
        securite, donc deux occasions de diverger. Le contrat d'entree ne
        comporte donc aucun champ de jeton.
        """
        from mcp.broker.models import PlaceOrderCommand

        assert set(PlaceOrderCommand.model_fields) == {"request"}
        assert "approval" not in BrokerOrderRequest.model_fields

    async def test_a_position_can_be_closed_by_the_gateway(self) -> None:
        harness = await build_harness()
        order = await harness.server("broker-write").call_tool(
            "place_order",
            {"request": REQUEST.model_dump(mode="json")},
            role=Role.EXECUTION_GATEWAY,
        )
        assert order.broker_position_id is not None

        closed = await harness.server("broker-write").call_tool(
            "close_position",
            {"broker_position_id": order.broker_position_id},
            role=Role.EXECUTION_GATEWAY,
        )

        assert closed.closed_at is not None


class TestSafetyLocks:
    @pytest.mark.parametrize("mode", [TradingMode.OBSERVE, TradingMode.SHADOW])
    async def test_observe_and_shadow_never_write(self, mode: TradingMode) -> None:
        """EXEC-010, FONCTIONNEMENT section 42 : aucun ordre dans ces modes."""
        harness = await build_harness(mode=mode)

        with pytest.raises(ToolError) as error:
            await harness.server("broker-write").call_tool(
                "place_order",
                {"request": REQUEST.model_dump(mode="json")},
                role=Role.EXECUTION_GATEWAY,
            )

        assert error.value.code is ToolErrorCode.PERMISSION_DENIED
        assert "WRITES_NOT_ALLOWED" in error.value.message
        assert "EXEC-010" in error.value.message

    @pytest.mark.parametrize(
        "tool",
        ["place_order", "cancel_order", "modify_stop", "modify_target", "close_position"],
    )
    async def test_every_write_tool_honours_the_mode(self, tool: str) -> None:
        harness = await build_harness(mode=TradingMode.OBSERVE)
        arguments = {
            "place_order": {"request": REQUEST.model_dump(mode="json")},
            "cancel_order": {"broker_order_id": "ord-1"},
            "modify_stop": {"broker_position_id": "pos-1", "stop": "1.0800"},
            "modify_target": {"broker_position_id": "pos-1", "target": "1.0900"},
            "close_position": {"broker_position_id": "pos-1"},
        }[tool]

        with pytest.raises(ToolError) as error:
            await harness.server("broker-write").call_tool(
                tool, arguments, role=Role.EXECUTION_GATEWAY
            )

        assert error.value.code is ToolErrorCode.PERMISSION_DENIED

    def test_a_live_broker_cannot_even_build_a_write_server(self) -> None:
        """EXEC-019, MASTER section 1.5 : un tel serveur ne doit pas exister."""

        class LiveBroker(MockBroker):
            @property
            def environment(self) -> BrokerEnvironment:
                return BrokerEnvironment.LIVE

        broker = LiveBroker(
            balance=Money.of(D(1000), "EUR"), config=MockBrokerConfig(slippage=D(0))
        )

        with pytest.raises(BrokerWriteRefused, match="EXEC-019"):
            build_broker_write_server(broker, settings=make_settings())

    async def test_the_read_server_works_with_any_environment(self) -> None:
        """Lire un compte reel n'est pas dangereux ; y ecrire l'est."""
        broker = MockBroker(
            balance=Money.of(D(1000), "EUR"), config=MockBrokerConfig(slippage=D(0))
        )
        server = build_broker_read_server(broker)

        account = await server.call_tool("get_account", {}, role=Role.HERMES)

        assert account.currency == "EUR"


class TestBrokerVersusLocalTruth:
    async def test_the_two_views_are_deliberately_separate(self) -> None:
        """Les confondre supprimerait l'ecart que la reconciliation detecte."""
        harness = await build_harness()
        harness.broker.inject_position(
            BrokerPosition(
                broker_position_id="fantome",
                pair=Pair("EUR_USD"),
                direction=Direction.LONG,
                quantity=D(1000),
                entry_price=Price(D("1.0800")),
                opened_at=NOW,
            )
        )

        broker_view = await harness.server("broker-read").call_tool(
            "get_positions", {}, role=Role.HERMES
        )
        local_view = await harness.server("portfolio").call_tool(
            "get_positions", {}, role=Role.HERMES
        )

        assert len(broker_view.positions) == 1
        assert local_view.positions == []
