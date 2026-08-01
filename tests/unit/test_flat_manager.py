"""Flat Manager : la fermeture obligatoire du soir (plan sections 14.3 et 14.4).

    21h30 blocage des entrees / 22h30 pre-reconciliation / 22h45 fermeture /
    22h50 verification. Vendredi : 20h45 et 21h00.

Le flat elimine d'un coup le risque de week-end, le swap et les positions
heritees. Deux choses sont verifiees ici, et elles ne sont pas de meme
nature : que la sequence tienne ses horaires, et que l'urgence de 22h45 ne
suspende jamais le chemin obligatoire vers le broker — Risk Engine, puis
Gateway, puis seulement le broker (invariant 4).

La constante `NOW` des fixtures d'execution est importee sous alias : le
depot en compte deux, incompatibles.
"""

from datetime import UTC, date, datetime, time
from decimal import Decimal
from uuid import uuid4

import pytest

from apps.flat_manager import FlatManager, FlatManagerConfig
from domain.enums import (
    Direction,
    FlatOutcome,
    OrderSide,
    OrderStatus,
    OrderType,
    RiskLockState,
)
from domain.models import FlatOperation, Order, PositionVerdict, TradingDay
from engines.calendar import ROUTINE_VERSION, TradingCalendarService
from infrastructure.execution import ACTIVE_ORDER_STATUSES
from tests.fixtures.execution import ENTRY, PAIR, STOP, TARGET
from tests.fixtures.execution import NOW as EXECUTION_NOW
from tests.fixtures.execution import Harness as ExecutionHarness

D = Decimal
CALENDAR = TradingCalendarService()

#: Lundi 3 aout 2026 (heure d'ete, Paris = UTC+2) et vendredi 7 aout.
MONDAY = date(2026, 8, 3)
FRIDAY = date(2026, 8, 7)


def _paris(day: date, hour: int, minute: int) -> datetime:
    """Instant UTC d'une heure de Paris : le seul convertisseur autorise."""
    return CALENDAR.at_local(day, time(hour, minute))


PRE_FLAT_AT = _paris(MONDAY, 22, 30)
FLAT_AT = _paris(MONDAY, 22, 45)
VERIFY_AT = _paris(MONDAY, 22, 50)


def _trading_day(trading_date: date = MONDAY) -> TradingDay:
    start, end = CALENDAR.trading_day_bounds(trading_date)
    return TradingDay(
        source="test",
        trading_date=trading_date,
        starts_at_utc=start,
        ends_at_utc=end,
        routine_version=ROUTINE_VERSION,
    )


def _pending_order(
    *, client_order_id: str = "ord-en-attente", status: OrderStatus = OrderStatus.PENDING
) -> Order:
    return Order(
        source="test",
        execution_request_id=uuid4(),
        client_order_id=client_order_id,
        approval_id=uuid4(),
        decision_id=uuid4(),
        pair=PAIR,
        direction=Direction.LONG,
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=D(50000),
        requested_price=ENTRY,
        stop=STOP,
        target=TARGET,
        status=status,
    )


def _operation(**overrides: object) -> FlatOperation:
    base: dict[str, object] = {
        "source": "test",
        "trading_day_id": uuid4(),
        "trading_date": MONDAY,
        "deadline": FLAT_AT,
        "started_at": FLAT_AT,
        "completed_at": FLAT_AT,
        "outcome": FlatOutcome.CLOSED.value,
        "positions_before": 1,
        "positions_after": 0,
        "orders_cancelled": 0,
    }
    base.update(overrides)
    return FlatOperation(**base)  # type: ignore[arg-type]


class StubCanceller:
    """Annulation d'ordre en attente, pilotee par le test."""

    def __init__(self, *, accepts: bool = True) -> None:
        self.accepts = accepts
        self.cancelled: list[str] = []

    async def cancel(self, order: Order, *, now: datetime) -> bool:
        self.cancelled.append(order.client_order_id)
        return self.accepts


class Flat:
    """Assemble le Flat Manager sur un Gateway, un Risk Engine et un broker reels."""

    def __init__(
        self,
        *,
        config: FlatManagerConfig | None = None,
        canceller: StubCanceller | None = None,
        reconciliation: bool = True,
    ) -> None:
        self.execution = ExecutionHarness()
        self.canceller = canceller
        self.day = _trading_day()
        self.manager = FlatManager(
            CALENDAR,
            self.execution.risk,
            self.execution.gateway,
            self.execution.repository,
            config=config,
            reconciliation=self.execution.reconciliation if reconciliation else None,
            canceller=canceller,
        )

    async def open_position(self) -> str:
        """Ouvre une position par le chemin complet et rend son id broker."""
        request = await self.execution.approved_request()
        result = await self.execution.gateway.execute(request, now=EXECUTION_NOW)
        assert result.position_id is not None
        position = await self.execution.repository.get_position(result.position_id)
        assert position is not None
        assert position.broker_position_id is not None
        return position.broker_position_id

    def trace(self) -> list[str]:
        """Trace l'ordre reel des appels : Risk Engine, Gateway, puis broker."""
        calls: list[str] = []
        risk_evaluate = self.execution.risk.evaluate_closure
        gateway_close = self.execution.gateway.close
        broker_close = self.execution.broker.close_position

        def evaluate_closure(proposal: object, position: object) -> object:
            calls.append("RISK")
            return risk_evaluate(proposal, position)  # type: ignore[arg-type]

        async def close(request: object, *, now: datetime | None = None) -> object:
            calls.append("GATEWAY")
            return await gateway_close(request, now=now)  # type: ignore[arg-type]

        async def close_position(broker_position_id: str) -> object:
            calls.append("BROKER")
            return await broker_close(broker_position_id)

        self.execution.risk.evaluate_closure = evaluate_closure  # type: ignore[method-assign]
        self.execution.gateway.close = close  # type: ignore[method-assign]
        self.execution.broker.close_position = close_position  # type: ignore[method-assign]
        return calls


class TestMilestones:
    """« 21h30 / 22h30 / 22h45 / 22h50 » (section 14.4)."""

    def test_the_evening_sequence_follows_the_document(self) -> None:
        flat = Flat()

        assert CALENDAR.entry_lock(MONDAY) == _paris(MONDAY, 21, 30)
        assert flat.manager.pre_flat_due(_paris(MONDAY, 22, 29)) is False
        assert flat.manager.pre_flat_due(PRE_FLAT_AT) is True
        assert flat.manager.flat_due(_paris(MONDAY, 22, 44)) is False
        assert flat.manager.flat_due(FLAT_AT) is True
        assert flat.manager.verification_due(_paris(MONDAY, 22, 49)) is False
        assert flat.manager.verification_due(VERIFY_AT) is True

    def test_the_milestones_are_strictly_ordered(self) -> None:
        """Fermer avant d'avoir reconcilie serait fermer un inventaire faux."""
        assert CALENDAR.entry_lock(MONDAY) < CALENDAR.pre_flat(MONDAY)
        assert CALENDAR.pre_flat(MONDAY) < CALENDAR.flat_deadline(MONDAY)
        assert CALENDAR.flat_deadline(MONDAY) < VERIFY_AT

    def test_friday_advances_the_whole_sequence(self) -> None:
        """ROUTINE-013 : vendredi, entry lock a 17h00 et flat a 21h00."""
        flat = Flat()

        assert CALENDAR.entry_lock(FRIDAY) == _paris(FRIDAY, 17, 0)
        assert flat.manager.pre_flat_due(_paris(FRIDAY, 20, 44)) is False
        assert flat.manager.pre_flat_due(_paris(FRIDAY, 20, 45)) is True
        assert flat.manager.flat_due(_paris(FRIDAY, 20, 59)) is False
        assert flat.manager.flat_due(_paris(FRIDAY, 21, 0)) is True

    def test_friday_keeps_the_same_gap_between_flat_and_verification(self) -> None:
        """La verification suit le flat de cinq minutes, quel que soit le jour."""
        flat = Flat()

        assert flat.manager.verification_due(_paris(FRIDAY, 21, 4)) is False
        assert flat.manager.verification_due(_paris(FRIDAY, 21, 5)) is True

    async def test_the_operation_records_the_deadline_of_its_own_day(self) -> None:
        flat = Flat()

        friday = await flat.manager.run(now=_paris(FRIDAY, 21, 0), trading_day=_trading_day(FRIDAY))

        assert friday.deadline == _paris(FRIDAY, 21, 0)
        assert friday.trading_date == FRIDAY


class TestClosingPath:
    """« Le chemin vers le broker n'est pas raccourci » (invariant 4)."""

    async def test_a_position_open_at_the_deadline_goes_through_risk_then_gateway(self) -> None:
        flat = Flat()
        await flat.open_position()
        calls = flat.trace()

        operation = await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        assert calls == ["RISK", "GATEWAY", "BROKER"]
        assert operation.outcome == FlatOutcome.CLOSED.value
        assert operation.positions_before == 1
        assert operation.positions_after == 0
        assert operation.is_clean is True
        assert operation.kill_switch_engaged is False

    async def test_the_broker_inventory_is_actually_emptied(self) -> None:
        flat = Flat()
        await flat.open_position()

        await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        assert await flat.execution.broker.get_positions() == []
        assert await flat.execution.repository.list_open_positions() == []

    async def test_an_already_flat_day_closes_nothing_and_calls_nobody(self) -> None:
        flat = Flat()
        calls = flat.trace()

        operation = await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        assert operation.outcome == FlatOutcome.NOTHING_TO_CLOSE.value
        assert operation.positions_before == 0
        assert operation.attempts == 1
        assert calls == []
        assert operation.kill_switch_engaged is False

    async def test_a_refusal_by_the_risk_engine_never_reaches_the_gateway(self) -> None:
        """Le Risk Engine reste en amont, meme pour une cloture (section 98)."""
        flat = Flat()
        await flat.open_position()
        calls = flat.trace()

        def refuse(proposal: object, position: object) -> object:
            calls.append("RISK")
            return _refusal(proposal, position)

        flat.execution.risk.evaluate_closure = refuse  # type: ignore[method-assign]
        operation = await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        assert "GATEWAY" not in calls
        assert "BROKER" not in calls
        assert any(failure.startswith("RISK_REFUSED") for failure in operation.failures)
        assert operation.outcome == FlatOutcome.FAILED.value


class TestPendingOrders:
    """« Un ordre en attente qui survit au flat rouvrirait une position la nuit. »"""

    async def test_pending_orders_are_cancelled(self) -> None:
        canceller = StubCanceller()
        flat = Flat(canceller=canceller)
        await flat.execution.repository.insert_order(_pending_order())

        operation = await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        assert canceller.cancelled == ["ord-en-attente"]
        assert operation.orders_cancelled == 1

    async def test_a_refused_cancellation_is_reported_not_swallowed(self) -> None:
        canceller = StubCanceller(accepts=False)
        flat = Flat(canceller=canceller)
        await flat.execution.repository.insert_order(_pending_order())

        operation = await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        assert operation.orders_cancelled == 0
        assert "CANCEL_REFUSED:ord-en-attente" in operation.failures

    async def test_without_a_canceller_the_pending_order_is_an_anomaly(self) -> None:
        """Aucune annulation improvisee : le Flat Manager n'ecrit pas chez le broker."""
        flat = Flat()
        await flat.execution.repository.insert_order(_pending_order())

        operation = await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        assert operation.orders_cancelled == 0
        assert "PENDING_ORDERS_NOT_CANCELLABLE:1" in operation.failures

    async def test_an_order_with_an_unknown_outcome_is_never_cancelled_blindly(self) -> None:
        """EXEC-012 : une issue broker inconnue se reconcilie, elle ne se devine pas."""
        canceller = StubCanceller()
        flat = Flat(canceller=canceller)
        await flat.execution.repository.insert_order(
            _pending_order(client_order_id="ord-inconnu", status=OrderStatus.UNKNOWN)
        )

        operation = await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        assert canceller.cancelled == []
        assert "UNKNOWN_ORDER_OUTCOME:1" in operation.failures
        assert OrderStatus.UNKNOWN in ACTIVE_ORDER_STATUSES


class TestBoundedRetry:
    """« Le retry est borne et sans temporisation » (section 14.3)."""

    async def test_after_the_last_attempt_the_kill_switch_is_engaged(self) -> None:
        flat = Flat(config=FlatManagerConfig(max_attempts=2), reconciliation=False)
        await flat.open_position()
        flat.execution.broker.disconnect()

        operation = await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        assert operation.attempts == 2
        assert operation.outcome == FlatOutcome.FAILED.value
        assert operation.positions_after == 1
        assert operation.is_clean is False
        assert operation.kill_switch_engaged is True
        state = await flat.execution.risk.current_state(now=FLAT_AT)
        assert state.lock_state is RiskLockState.KILL_SWITCH

    async def test_each_attempt_rereads_the_inventory(self) -> None:
        """Une position fermee entre-temps n'est pas retentee."""
        flat = Flat(config=FlatManagerConfig(max_attempts=3))
        await flat.open_position()
        calls = flat.trace()

        operation = await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        assert operation.attempts == 1
        assert calls.count("BROKER") == 1

    async def test_a_replay_of_the_sequence_closes_nothing_twice(self) -> None:
        flat = Flat()
        await flat.open_position()
        first = await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        second = await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        assert first.outcome == FlatOutcome.CLOSED.value
        assert second.outcome == FlatOutcome.NOTHING_TO_CLOSE.value
        state = await flat.execution.risk.current_state(now=FLAT_AT)
        assert state.open_positions == 0

    async def test_the_simulation_switch_never_locks_a_real_state(self) -> None:
        """`kill_switch_on_failure=False` n'existe que pour les rejeux."""
        flat = Flat(
            config=FlatManagerConfig(max_attempts=1, kill_switch_on_failure=False),
            reconciliation=False,
        )
        await flat.open_position()
        flat.execution.broker.disconnect()

        operation = await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        assert operation.outcome == FlatOutcome.FAILED.value
        assert operation.kill_switch_engaged is False


class TestPreReconciliation:
    """« Fermer un inventaire faux est pire que ne rien fermer » (section 14.4)."""

    async def test_a_discrepancy_is_recorded_before_the_flat(self) -> None:
        flat = Flat()
        broker_id = await flat.open_position()
        flat.execution.broker.drop_position(broker_id)

        operation = await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        assert any(f.startswith("RECONCILIATION_MISMATCH") for f in operation.failures)

    async def test_an_unwired_reconciliation_is_declared_not_assumed_clean(self) -> None:
        flat = Flat(reconciliation=False)

        operation = await flat.manager.run(now=FLAT_AT, trading_day=flat.day)

        assert "PRE_RECONCILIATION_UNAVAILABLE" in operation.failures

    async def test_an_unreachable_broker_is_reported_before_closing(self) -> None:
        flat = Flat()
        flat.execution.broker.disconnect()

        report = await flat.manager.pre_reconcile(now=PRE_FLAT_AT)

        assert report is not None
        assert report.broker_reachable is False


class TestVerification:
    """« Le broker fait foi, pas notre compte rendu » (22h50, section 14.4)."""

    async def test_a_clean_operation_is_returned_untouched(self) -> None:
        flat = Flat()
        operation = _operation(positions_before=1, positions_after=0)

        verified = await flat.manager.verify(operation, now=VERIFY_AT)

        assert verified is operation

    async def test_a_position_still_open_at_the_verification_locks_the_system(self) -> None:
        flat = Flat()
        await flat.open_position()
        operation = _operation(positions_before=1, positions_after=0)

        verified = await flat.manager.verify(operation, now=VERIFY_AT)

        assert verified.positions_after == 1
        assert verified.outcome == FlatOutcome.FAILED.value
        assert verified.is_clean is False
        assert verified.kill_switch_engaged is True
        assert "VERIFICATION" in verified.failures[-1]
        state = await flat.execution.risk.current_state(now=VERIFY_AT)
        assert state.lock_state is RiskLockState.KILL_SWITCH

    async def test_the_verification_bumps_the_version_instead_of_mutating(self) -> None:
        flat = Flat()
        await flat.open_position()
        operation = _operation(positions_before=1, positions_after=0)

        verified = await flat.manager.verify(operation, now=VERIFY_AT)

        assert verified.version == operation.version + 1
        assert verified.completed_at == VERIFY_AT
        assert operation.positions_after == 0


class TestFlatOperationContract:
    """`is_clean` ne regarde qu'une chose : ce qui reste ouvert."""

    def test_only_an_empty_inventory_is_clean(self) -> None:
        assert _operation(positions_before=2, positions_after=0).is_clean is True
        assert _operation(positions_before=2, positions_after=1).is_clean is False
        assert _operation(positions_before=0, positions_after=0).is_clean is True

    def test_a_partial_close_is_not_clean_even_with_progress(self) -> None:
        """Fermer deux positions sur trois laisse une exposition nocturne."""
        partial = _operation(
            positions_before=3, positions_after=1, outcome=FlatOutcome.PARTIAL.value
        )

        assert partial.is_clean is False
        assert FlatOutcome.PARTIAL.is_clean is False
        assert FlatOutcome.NOTHING_TO_CLOSE.is_clean is True
        assert FlatOutcome.CLOSED.is_clean is True

    def test_an_operation_always_counts_at_least_one_attempt(self) -> None:
        assert _operation().attempts == 1


def _refusal(proposal: object, position: object) -> PositionVerdict:
    """Verdict de refus minimal, du meme type que celui du Risk Engine."""
    return PositionVerdict(
        proposal_id=proposal.proposal_id,  # type: ignore[attr-defined]
        position_id=position.id,  # type: ignore[attr-defined]
        approved=False,
        reason="POSITION_NOT_OPEN",
        rejected_codes=["POSITION_NOT_OPEN"],
        failed_rules=["RISK-031"],
        engine_version="1.0.0",
    )


def test_the_flat_manager_never_writes_to_the_broker_itself() -> None:
    """Garde-fou structurel : seul l'Execution Gateway ecrit (invariant 4)."""
    import inspect

    from apps.flat_manager import manager as module

    source = inspect.getsource(module)

    assert "BrokerAdapter" not in source
    assert "place_order" not in source
    assert "close_position" not in source


def test_the_flat_manager_holds_no_broker_reference() -> None:
    """Un port broker en attribut serait un contournement possible du Gateway."""
    flat = Flat()

    held = [value for value in vars(flat.manager).values() if not callable(value)]

    assert flat.execution.broker not in held


def test_utc_is_enforced_on_the_flat_operation() -> None:
    """Convention du depot : un datetime naif ne franchit aucun contrat."""
    with pytest.raises(Exception, match=r"naif|naive|UTC|utc"):
        _operation(deadline=datetime(2026, 8, 3, 20, 45))  # noqa: DTZ001


def test_the_business_day_boundary_leaves_no_gap_after_the_flat() -> None:
    """Entre le flat (22h45) et le reset (23h00), la journee court encore."""
    _start, end = CALENDAR.trading_day_bounds(MONDAY)

    assert FLAT_AT < VERIFY_AT < end
    assert end == datetime(2026, 8, 3, 21, 0, tzinfo=UTC)
