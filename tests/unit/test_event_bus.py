"""Event Bus : outbox et politique de routage (phase 9 — PLAN sections 88-92).

Le critere de sortie de la phase — « Hermes peut dormir entre deux
evenements » — repose sur deux proprietes verifiees ici : rien ne se perd
(outbox, retries, lettre morte), et rien ne reveille Hermes inutilement
(politique de routage).
"""

from decimal import Decimal

from apps.event_worker import (
    CHECKS,
    NEVER_WAKE_HERMES,
    ROUTING,
    EventWorker,
    WorkerConfig,
    route,
)
from domain.enums import EventPolicy, EventStatus, EventType, RiskLockState
from domain.models import Pair
from infrastructure.events import InMemoryEventRepository
from infrastructure.hermes import InMemorySetupRepository, InMemoryWatchConditionRepository
from tests.fixtures.execution import NOW, PAIR
from tests.fixtures.execution import Harness as ExecutionHarness
from tests.fixtures.watcher import make_event

D = Decimal


class RecordingWake:
    """Handler de reveil qui enregistre au lieu d'invoquer un LLM."""

    def __init__(self, *, decides: bool = True) -> None:
        self.calls: list[tuple[Pair, str]] = []
        self._decides = decides

    async def __call__(self, pair: Pair, *, trigger: str, now: object) -> bool:
        self.calls.append((pair, trigger))
        return self._decides


class TestOutbox:
    async def test_publishing_twice_the_same_fact_is_ignored(self) -> None:
        """La cle de deduplication est unique (MASTER section 30)."""
        events = InMemoryEventRepository()
        envelope = make_event(EventType.CANDLE_H1_CLOSED)

        assert await events.publish(envelope) is True
        assert await events.publish(envelope) is False
        assert len(events) == 1

    async def test_claiming_moves_events_to_processing(self) -> None:
        events = InMemoryEventRepository()
        await events.publish(make_event(EventType.CANDLE_H1_CLOSED))

        claimed = await events.claim_batch(10, now=NOW)

        assert len(claimed) == 1
        assert claimed[0].status is EventStatus.PROCESSING
        # Un second worker ne reclame rien : pas de double traitement.
        assert await events.claim_batch(10, now=NOW) == []

    async def test_a_failure_returns_the_event_to_pending(self) -> None:
        events = InMemoryEventRepository()
        envelope = make_event(EventType.CANDLE_H1_CLOSED)
        await events.publish(envelope)
        await events.claim_batch(10, now=NOW)

        status = await events.mark_failed(envelope.event_id, "boum", max_attempts=3, now=NOW)

        assert status is EventStatus.PENDING
        assert len(await events.claim_batch(10, now=NOW)) == 1

    async def test_repeated_failures_end_in_dead_letter(self) -> None:
        """Rejouer indefiniment masquerait le defaut au lieu de le montrer."""
        events = InMemoryEventRepository()
        envelope = make_event(EventType.CANDLE_H1_CLOSED)
        await events.publish(envelope)

        for _ in range(3):
            await events.claim_batch(10, now=NOW)
            status = await events.mark_failed(envelope.event_id, "boum", max_attempts=3, now=NOW)

        assert status is EventStatus.DEAD_LETTER
        assert await events.claim_batch(10, now=NOW) == []

    async def test_counts_by_status_are_exposed(self) -> None:
        events = InMemoryEventRepository()
        await events.publish(make_event(EventType.CANDLE_H1_CLOSED))
        await events.publish(make_event(EventType.ZONE_BROKEN))
        claimed = await events.claim_batch(1, now=NOW)
        await events.mark_processed(claimed[0].event_id, now=NOW)

        counts = await events.count_by_status()

        assert counts[EventStatus.PROCESSED] == 1
        assert counts[EventStatus.PENDING] == 1


class TestRoutingPolicy:
    def test_every_event_type_is_routed(self) -> None:
        """Ajouter un evenement sans decider de son routage casse la CI."""
        assert set(ROUTING) == set(EventType)

    def test_safety_events_never_wake_a_llm(self) -> None:
        """Invariants 3 et 11 : une securite ne depend pas d'un modele."""
        for event_type in NEVER_WAKE_HERMES:
            assert ROUTING[event_type] is not EventPolicy.WAKE_HERMES

    def test_spread_is_handled_deterministically(self) -> None:
        """PLAN section 92, exemple explicite du document."""
        assert route(EventType.SPREAD_ABNORMAL) is EventPolicy.DETERMINISTIC_CHECK

    def test_data_feed_failure_engages_the_kill_switch(self) -> None:
        assert route(EventType.DATA_FEED_FAILURE) is EventPolicy.KILL_SWITCH

    def test_broker_disconnection_reconciles_rather_than_liquidates(self) -> None:
        """FONCTIONNEMENT section 38 : « no new trade », pas de liquidation."""
        assert route(EventType.BROKER_DISCONNECTED) is EventPolicy.DETERMINISTIC_CHECK
        assert CHECKS[EventType.BROKER_DISCONNECTED].value == "RECONCILE_BROKER"

    def test_order_lifecycle_events_are_deterministic(self) -> None:
        for event_type in (
            EventType.ORDER_FILLED,
            EventType.STOP_HIT,
            EventType.TP_HIT,
            EventType.POSITION_CLOSED,
        ):
            assert ROUTING[event_type] is EventPolicy.UPDATE_STATE

    def test_every_deterministic_check_has_an_implementation(self) -> None:
        for event_type, policy in ROUTING.items():
            if policy is EventPolicy.DETERMINISTIC_CHECK:
                assert event_type in CHECKS, event_type.value


class TestEventWorker:
    async def test_a_wake_event_triggers_a_cycle(self) -> None:
        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        wake = RecordingWake()
        await events.publish(make_event(EventType.PRICE_ZONE_ENTERED))
        worker = EventWorker(events, harness.risk, wake=wake)

        report = await worker.run_once(now=NOW)

        assert report.processed == 1
        assert report.wakes == 1
        assert wake.calls == [(PAIR, "PRICE_ZONE_ENTERED")]

    async def test_wake_disabled_consumes_without_calling_hermes(self) -> None:
        """Mode OBSERVE : les evenements sont traces, aucun cycle ne demarre."""
        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        wake = RecordingWake()
        await events.publish(make_event(EventType.PRICE_ZONE_ENTERED))
        worker = EventWorker(
            events, harness.risk, wake=wake, config=WorkerConfig(wake_enabled=False)
        )

        report = await worker.run_once(now=NOW)

        assert report.processed == 1
        assert report.wakes == 0
        assert wake.calls == []

    async def test_a_kill_switch_event_engages_the_risk_engine(self) -> None:
        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        await events.publish(make_event(EventType.DATA_FEED_FAILURE))
        wake = RecordingWake()
        worker = EventWorker(events, harness.risk, wake=wake)

        await worker.run_once(now=NOW)

        state = await harness.risk.current_state(now=NOW)
        assert state.lock_state is RiskLockState.KILL_SWITCH
        # Le kill switch ne passe jamais par un LLM (invariant 11).
        assert wake.calls == []

    async def test_a_kill_switch_never_closes_a_position(self) -> None:
        """MASTER section 24 : l'effet par defaut est NO_NEW_ORDERS."""
        harness = ExecutionHarness()
        request = await harness.approved_request()
        await harness.gateway.execute(request, now=NOW)
        events = InMemoryEventRepository()
        await events.publish(make_event(EventType.DATA_FEED_FAILURE))

        await EventWorker(events, harness.risk).run_once(now=NOW)

        open_positions = await harness.repository.list_open_positions()
        assert len(open_positions) == 1

    async def test_a_position_closed_event_updates_the_risk_state(self) -> None:
        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        await events.publish(
            make_event(
                EventType.POSITION_CLOSED,
                entity_id="pos-1",
                payload={"realized_pnl": "500", "currency": "EUR"},
            )
        )

        await EventWorker(events, harness.risk).run_once(now=NOW)

        state = await harness.risk.current_state(now=NOW)
        assert state.closed_wins_today == 1
        assert state.lock_state is RiskLockState.LOCKED_WIN

    async def test_the_same_closure_twice_is_counted_once(self) -> None:
        """Livraison at-least-once : le consommateur doit etre idempotent."""
        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        envelope = make_event(
            EventType.POSITION_CLOSED,
            entity_id="pos-1",
            payload={"realized_pnl": "500", "currency": "EUR"},
        )
        await events.publish(envelope)
        worker = EventWorker(events, harness.risk)

        await worker.run_once(now=NOW)
        # Rejeu force : l'evenement repasse en PENDING.
        await events.mark_failed(envelope.event_id, "rejeu force", now=NOW)
        await worker.run_once(now=NOW)

        state = await harness.risk.current_state(now=NOW)
        assert state.closed_wins_today == 1

    async def test_a_failing_handler_sends_the_event_back_to_pending(self) -> None:
        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        await events.publish(make_event(EventType.PRICE_ZONE_ENTERED))

        class ExplodingWake:
            async def __call__(self, pair: Pair, *, trigger: str, now: object) -> bool:
                raise RuntimeError("cycle casse")

        worker = EventWorker(events, harness.risk, wake=ExplodingWake())

        report = await worker.run_once(now=NOW)

        assert report.failed == 1
        assert report.processed == 0
        assert (await events.count_by_status())[EventStatus.PENDING] == 1

    async def test_an_event_that_keeps_failing_reaches_dead_letter(self) -> None:
        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        await events.publish(make_event(EventType.PRICE_ZONE_ENTERED))

        class ExplodingWake:
            async def __call__(self, pair: Pair, *, trigger: str, now: object) -> bool:
                raise RuntimeError("cycle casse")

        worker = EventWorker(
            events, harness.risk, wake=ExplodingWake(), config=WorkerConfig(max_attempts=2)
        )

        await worker.run_once(now=NOW)
        report = await worker.run_once(now=NOW)

        assert report.dead_lettered == 1
        assert (await events.count_by_status())[EventStatus.DEAD_LETTER] == 1

    async def test_a_broker_disconnection_triggers_reconciliation(self) -> None:
        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        await events.publish(make_event(EventType.BROKER_DISCONNECTED, pair=None))
        worker = EventWorker(events, harness.risk, reconciliation=harness.reconciliation)

        report = await worker.run_once(now=NOW)

        assert report.processed == 1
        assert report.by_policy["DETERMINISTIC_CHECK"] == 1

    async def test_an_expired_setup_is_marked_and_its_watches_deactivated(self) -> None:
        from domain.enums import SetupState, WatchConditionType
        from domain.models import Setup
        from tests.fixtures.execution import VERSIONS
        from tests.fixtures.watcher import make_condition

        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        setups = InMemorySetupRepository()
        watches = InMemoryWatchConditionRepository()
        setup = Setup(source="test", pair=PAIR, direction="LONG", strategy_versions=VERSIONS)
        await setups.save(setup)
        await watches.insert(make_condition(WatchConditionType.CANDLE_CLOSE, setup_id=setup.id))
        await events.publish(
            make_event(
                EventType.SETUP_EXPIRED,
                entity_id=str(setup.id),
                payload={"setup_id": str(setup.id)},
            )
        )

        await EventWorker(events, harness.risk, setups=setups, watches=watches).run_once(now=NOW)

        stored = await setups.get(setup.id)
        assert stored is not None
        assert stored.state is SetupState.EXPIRED
        assert await watches.list_active() == []
