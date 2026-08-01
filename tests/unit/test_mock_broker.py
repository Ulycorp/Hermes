"""MockBroker : les neuf capacites imposees par PLAN section 60.

place / fill / cancel / modify / close / trigger SL / trigger TP /
simulate slippage / disconnect.
"""

from decimal import Decimal

import pytest

from domain.enums import (
    BrokerEnvironment,
    CloseReason,
    Direction,
    OrderSide,
    OrderStatus,
    OrderType,
)
from domain.models import BrokerOrderRequest, BrokerPosition, Money, Price
from infrastructure.broker import (
    BrokerUnavailable,
    DuplicateClientOrderId,
    MockBroker,
    MockBrokerConfig,
    OrderRejected,
    UnknownPosition,
)
from tests.fixtures.execution import NOW, PAIR

D = Decimal


def broker(**config: object) -> MockBroker:
    instance = MockBroker(
        balance=Money.of(D(100000), "EUR"),
        config=MockBrokerConfig(**config),  # type: ignore[arg-type]
    )
    instance.set_price(PAIR, D("1.0820"))
    return instance


def order_request(client_order_id: str = "cli-1", **overrides: object) -> BrokerOrderRequest:
    base: dict[str, object] = {
        "client_order_id": client_order_id,
        "pair": PAIR,
        "side": OrderSide.BUY,
        "order_type": OrderType.MARKET,
        "quantity": D(100000),
        "requested_price": Price(D("1.0820")),
        "stop": Price(D("1.0770")),
        "target": Price(D("1.0920")),
    }
    base.update(overrides)
    return BrokerOrderRequest(**base)  # type: ignore[arg-type]


class TestIdentity:
    def test_environment_is_always_demo(self) -> None:
        """Le mock ne peut jamais etre confondu avec un broker reel."""
        assert broker().environment is BrokerEnvironment.DEMO


class TestPlaceAndFill:
    async def test_market_order_fills_immediately(self) -> None:
        instance = broker()

        order = await instance.place_order(order_request())

        assert order.status is OrderStatus.FILLED
        assert order.filled_price == Price(D("1.0820"))
        assert order.broker_position_id is not None

    async def test_fill_creates_an_open_position(self) -> None:
        instance = broker()
        await instance.place_order(order_request())

        positions = await instance.get_positions()

        assert len(positions) == 1
        assert positions[0].direction is Direction.LONG
        assert positions[0].quantity == D(100000)
        assert positions[0].is_open

    async def test_limit_order_stays_pending(self) -> None:
        instance = broker()

        order = await instance.place_order(
            order_request(order_type=OrderType.LIMIT, requested_price=Price(D("1.0700")))
        )

        assert order.status is OrderStatus.SUBMITTED
        assert await instance.get_positions() == []

    async def test_duplicate_client_order_id_is_refused(self) -> None:
        """Idempotence cote broker (PLAN section 64)."""
        instance = broker()
        await instance.place_order(order_request("cli-1"))

        with pytest.raises(DuplicateClientOrderId):
            await instance.place_order(order_request("cli-1"))

    async def test_explicit_rejection(self) -> None:
        instance = broker()
        instance.reject_next_orders("INSUFFICIENT_MARGIN")

        with pytest.raises(OrderRejected, match="INSUFFICIENT_MARGIN"):
            await instance.place_order(order_request())


class TestSlippage:
    async def test_buy_slips_upwards(self) -> None:
        """Le slippage est toujours defavorable."""
        instance = broker(slippage=D("0.0002"))

        order = await instance.place_order(order_request())

        assert order.filled_price == Price(D("1.0822"))

    async def test_sell_slips_downwards(self) -> None:
        instance = broker(slippage=D("0.0002"))

        order = await instance.place_order(
            order_request(side=OrderSide.SELL, stop=Price(D("1.0870")), target=Price(D("1.0720")))
        )

        assert order.filled_price == Price(D("1.0818"))

    async def test_half_spread_adds_to_the_cost(self) -> None:
        instance = broker(slippage=D("0.0001"), half_spread=D("0.0001"))

        order = await instance.place_order(order_request())

        assert order.filled_price == Price(D("1.0822"))


class TestTriggers:
    async def test_target_hit_closes_the_position(self) -> None:
        instance = broker()
        await instance.place_order(order_request())

        closed = instance.advance_price(PAIR, D("1.0920"))

        assert len(closed) == 1
        assert closed[0].close_reason is CloseReason.TARGET_HIT
        assert closed[0].realized_pnl is not None
        assert closed[0].realized_pnl.amount > 0
        assert await instance.get_positions() == []

    async def test_stop_hit_closes_the_position(self) -> None:
        instance = broker()
        await instance.place_order(order_request())

        closed = instance.advance_price(PAIR, D("1.0770"))

        assert closed[0].close_reason is CloseReason.STOP_HIT
        assert closed[0].realized_pnl is not None
        assert closed[0].realized_pnl.amount < 0

    async def test_stop_wins_when_both_would_trigger(self) -> None:
        """Hypothese pessimiste documentee : le stop prime."""
        instance = broker()
        await instance.place_order(order_request())

        # Un mouvement extreme franchirait les deux bornes.
        closed = instance.advance_price(PAIR, D("1.0700"))

        assert closed[0].close_reason is CloseReason.STOP_HIT

    async def test_stop_slippage_worsens_the_exit(self) -> None:
        """Gap au declenchement du stop (sheet section 31)."""
        instance = broker(stop_slippage=D("0.0005"))
        await instance.place_order(order_request())

        closed = instance.advance_price(PAIR, D("1.0770"))

        assert closed[0].realized_pnl is not None
        # Sortie a 1.0765 au lieu de 1.0770 : perte superieure au theorique.
        assert closed[0].realized_pnl.amount == D("-550.0000")

    async def test_short_position_triggers_are_mirrored(self) -> None:
        instance = broker()
        await instance.place_order(
            order_request(side=OrderSide.SELL, stop=Price(D("1.0870")), target=Price(D("1.0720")))
        )

        closed = instance.advance_price(PAIR, D("1.0720"))

        assert closed[0].close_reason is CloseReason.TARGET_HIT
        assert closed[0].realized_pnl is not None
        assert closed[0].realized_pnl.amount > 0

    async def test_price_move_without_trigger_keeps_the_position(self) -> None:
        instance = broker()
        await instance.place_order(order_request())

        assert instance.advance_price(PAIR, D("1.0850")) == []
        assert len(await instance.get_positions()) == 1


class TestModifyCancelClose:
    async def test_modify_stop_and_target(self) -> None:
        instance = broker()
        order = await instance.place_order(order_request())
        assert order.broker_position_id is not None

        await instance.modify_stop(order.broker_position_id, Price(D("1.0800")))
        updated = await instance.modify_target(order.broker_position_id, Price(D("1.0950")))

        assert updated.stop == Price(D("1.0800"))
        assert updated.target == Price(D("1.0950"))

    async def test_tightened_stop_triggers_earlier(self) -> None:
        instance = broker()
        order = await instance.place_order(order_request())
        assert order.broker_position_id is not None
        await instance.modify_stop(order.broker_position_id, Price(D("1.0800")))

        closed = instance.advance_price(PAIR, D("1.0800"))

        assert closed[0].close_reason is CloseReason.STOP_HIT

    async def test_cancel_a_pending_order(self) -> None:
        instance = broker()
        order = await instance.place_order(
            order_request(order_type=OrderType.LIMIT, requested_price=Price(D("1.0700")))
        )

        cancelled = await instance.cancel_order(order.broker_order_id)

        assert cancelled.status is OrderStatus.CANCELLED
        assert await instance.get_orders() == []

    async def test_close_position_manually(self) -> None:
        instance = broker()
        order = await instance.place_order(order_request())
        assert order.broker_position_id is not None
        instance.set_price(PAIR, D("1.0850"))

        closed = await instance.close_position(order.broker_position_id)

        assert closed.close_reason is CloseReason.STRATEGY_CLOSE
        assert closed.realized_pnl is not None
        assert closed.realized_pnl.amount == D("300.00000")

    async def test_closing_twice_is_refused(self) -> None:
        instance = broker()
        order = await instance.place_order(order_request())
        assert order.broker_position_id is not None
        await instance.close_position(order.broker_position_id)

        with pytest.raises(UnknownPosition):
            await instance.close_position(order.broker_position_id)


class TestDisconnect:
    async def test_every_call_fails_while_disconnected(self) -> None:
        instance = broker()
        instance.disconnect()

        for call in (
            instance.get_account(),
            instance.get_positions(),
            instance.place_order(order_request()),
        ):
            with pytest.raises(BrokerUnavailable):
                await call

    async def test_reconnect_restores_service(self) -> None:
        instance = broker()
        instance.disconnect()
        instance.reconnect()

        assert await instance.get_positions() == []


class TestAccount:
    async def test_equity_follows_realized_pnl(self) -> None:
        instance = broker()
        await instance.place_order(order_request())
        instance.advance_price(PAIR, D("1.0920"))

        account = await instance.get_account()

        assert account.balance == Money.of(D(100000), "EUR")
        assert account.equity.amount == D(100000) + D(1000)
        assert account.open_position_count == 0


class TestSimulationHelpers:
    async def test_injected_position_is_visible(self) -> None:
        instance = broker()
        instance.inject_position(
            BrokerPosition(
                broker_position_id="pos-x",
                pair=PAIR,
                direction=Direction.LONG,
                quantity=D(1000),
                entry_price=Price(D("1.0800")),
                opened_at=NOW,
            )
        )

        assert len(await instance.get_positions()) == 1

    async def test_dropped_position_disappears(self) -> None:
        instance = broker()
        order = await instance.place_order(order_request())
        assert order.broker_position_id is not None

        instance.drop_position(order.broker_position_id)

        assert await instance.get_positions() == []
