"""Reconciliation local / broker (PLAN section 65).

Les cinq ecarts imposes par le document, et l'escalade en kill switch.
"""

from decimal import Decimal
from uuid import uuid4

from domain.enums import Direction, DiscrepancyKind, PositionState, RiskLockState
from domain.models import BrokerPosition, Position, Price
from gateways.execution import compare_positions
from tests.fixtures.execution import NOW, PAIR, Harness, make_proposal

D = Decimal


def local_position(**overrides: object) -> Position:
    base: dict[str, object] = {
        "source": "test",
        "pair": PAIR,
        "direction": Direction.LONG,
        "state": PositionState.OPEN,
        "quantity": D(100000),
        "stop": Price(D("1.0770")),
        "target": Price(D("1.0920")),
        "broker_position_id": "pos-1",
        "opened_at": NOW,
    }
    base.update(overrides)
    return Position(**base)  # type: ignore[arg-type]


def broker_position(**overrides: object) -> BrokerPosition:
    base: dict[str, object] = {
        "broker_position_id": "pos-1",
        "pair": PAIR,
        "direction": Direction.LONG,
        "quantity": D(100000),
        "entry_price": Price(D("1.0820")),
        "stop": Price(D("1.0770")),
        "target": Price(D("1.0920")),
        "opened_at": NOW,
    }
    base.update(overrides)
    return BrokerPosition(**base)  # type: ignore[arg-type]


class TestComparison:
    def test_identical_inventories_have_no_discrepancy(self) -> None:
        assert compare_positions([local_position()], [broker_position()]) == []

    def test_missing_local(self) -> None:
        """Le broker detient une position inconnue du systeme."""
        found = compare_positions([], [broker_position()])

        assert [d.kind for d in found] == [DiscrepancyKind.MISSING_LOCAL]
        assert found[0].broker_position_id == "pos-1"

    def test_missing_broker(self) -> None:
        found = compare_positions([local_position()], [])

        assert [d.kind for d in found] == [DiscrepancyKind.MISSING_BROKER]
        assert found[0].position_id is not None

    def test_quantity_mismatch(self) -> None:
        found = compare_positions(
            [local_position(quantity=D(100000))],
            [broker_position(quantity=D(50000))],
        )

        assert [d.kind for d in found] == [DiscrepancyKind.QUANTITY_MISMATCH]
        assert found[0].local_value == "100000"
        assert found[0].broker_value == "50000"

    def test_stop_mismatch(self) -> None:
        found = compare_positions([local_position()], [broker_position(stop=Price(D("1.0700")))])

        assert [d.kind for d in found] == [DiscrepancyKind.STOP_MISMATCH]

    def test_target_mismatch(self) -> None:
        found = compare_positions([local_position()], [broker_position(target=Price(D("1.1000")))])

        assert [d.kind for d in found] == [DiscrepancyKind.TARGET_MISMATCH]

    def test_missing_stop_on_one_side_is_a_mismatch(self) -> None:
        """Un stop absent chez le broker est une exposition non protegee."""
        found = compare_positions([local_position()], [broker_position(stop=None)])

        assert [d.kind for d in found] == [DiscrepancyKind.STOP_MISMATCH]

    def test_several_discrepancies_are_all_reported(self) -> None:
        found = compare_positions(
            [local_position()],
            [broker_position(quantity=D(1), stop=Price(D("1.05")))],
        )

        assert {d.kind for d in found} == {
            DiscrepancyKind.QUANTITY_MISMATCH,
            DiscrepancyKind.STOP_MISMATCH,
        }

    def test_result_is_deterministic(self) -> None:
        local = [local_position(broker_position_id=f"pos-{i}") for i in range(5)]
        remote = [broker_position(broker_position_id=f"pos-{i}") for i in range(3, 8)]

        first = compare_positions(local, remote)
        second = compare_positions(list(reversed(local)), list(reversed(remote)))

        assert first == second


class TestReconciliationService:
    async def test_consistent_state_does_not_escalate(self) -> None:
        harness = Harness()
        await harness.gateway.execute(await harness.approved_request(), now=NOW)

        report = await harness.reconciliation.reconcile(now=NOW)

        assert report.is_consistent is True
        assert report.kill_switch_engaged is False
        assert report.local_open_positions == 1
        assert report.broker_open_positions == 1
        state = await harness.risk.current_state(now=NOW)
        assert state.lock_state is not RiskLockState.KILL_SWITCH

    async def test_unknown_broker_position_engages_the_kill_switch(self) -> None:
        """PLAN section 136 : « unknown exposure » est critique."""
        harness = Harness()
        harness.broker.inject_position(broker_position(broker_position_id="pos-fantome"))

        report = await harness.reconciliation.reconcile(now=NOW)

        assert report.kill_switch_engaged is True
        assert [d.kind for d in report.discrepancies] == [DiscrepancyKind.MISSING_LOCAL]
        state = await harness.risk.current_state(now=NOW)
        assert state.lock_state is RiskLockState.KILL_SWITCH

    async def test_position_vanished_from_broker_escalates(self) -> None:
        harness = Harness()
        result = await harness.gateway.execute(await harness.approved_request(), now=NOW)
        position = await harness.repository.get_position(result.position_id)  # type: ignore[arg-type]
        assert position is not None
        assert position.broker_position_id is not None
        harness.broker.drop_position(position.broker_position_id)

        report = await harness.reconciliation.reconcile(now=NOW)

        assert [d.kind for d in report.discrepancies] == [DiscrepancyKind.MISSING_BROKER]
        assert report.kill_switch_engaged is True

    async def test_disconnected_broker_is_itself_critical(self) -> None:
        """MASTER section 24 : « broker disconnected » declenche le kill switch."""
        harness = Harness()
        harness.broker.disconnect()

        report = await harness.reconciliation.reconcile(now=NOW)

        assert report.broker_reachable is False
        assert report.is_consistent is False
        assert report.kill_switch_engaged is True
        state = await harness.risk.current_state(now=NOW)
        assert state.lock_state is RiskLockState.KILL_SWITCH

    async def test_order_with_unknown_outcome_escalates(self) -> None:
        """Un ordre dont l'issue est inconnue rend l'exposition incertaine."""
        harness = Harness()
        request = await harness.approved_request()
        harness.broker.disconnect()
        await harness.gateway.execute(request, now=NOW)
        harness.broker.reconnect()

        report = await harness.reconciliation.reconcile(now=NOW)

        assert report.kill_switch_engaged is True
        assert report.discrepancies == []  # l'ecart vient de l'ordre, pas des positions

    async def test_after_kill_switch_no_new_execution_is_approved(self) -> None:
        """Le kill switch coupe reellement le flux de nouveaux trades."""
        harness = Harness()
        harness.broker.inject_position(broker_position(broker_position_id="pos-fantome"))
        await harness.reconciliation.reconcile(now=NOW)

        evaluation = await harness.risk.evaluate(make_proposal(), now=NOW)

        assert evaluation.approved is False
        assert evaluation.reason == "KILL_SWITCH_ENGAGED"
        assert evaluation.approval is None

    async def test_report_uses_a_stable_identifier(self) -> None:
        harness = Harness()

        report = await harness.reconciliation.reconcile(now=NOW)

        assert report.gateway_version == "1.0.0"
        assert report.checked_at == NOW


def test_position_id_is_reported_for_local_side_discrepancies() -> None:
    position_id = uuid4()
    found = compare_positions([local_position(id=position_id)], [])

    assert found[0].position_id == position_id
