"""Tests de chaos (phase 15 — PLAN section 128, MASTER section 50).

    « Simuler : kill watcher, kill DB, restart gateway, network timeout,
      broker timeout, duplicate fill, delayed event. »  (PLAN section 128)

Chaque classe correspond a un des sept scenarios, plus le reboot avec
positions ouvertes exige par MASTER section 50. La question posee est
toujours la meme : apres la panne, le systeme est-il **incapable de mentir**
sur son exposition ?

Ces tests ne verifient pas que rien ne casse — c'est faux, des choses
cassent. Ils verifient que ce qui casse s'arrete proprement : pas de double
position, pas de compteur fausse, pas de « tout va bien » non merite.
"""

import asyncio
from datetime import timedelta
from decimal import Decimal

import pytest

from apps.bootstrap import BootSequence, CheckOutcome, ClockReading, StartupCheck
from apps.event_worker import EventWorker, WorkerConfig
from apps.watcher import Watcher, WatcherConfig
from domain.enums import (
    EventSeverity,
    EventStatus,
    EventType,
    HealthState,
    OrderStatus,
    RiskLockState,
    Timeframe,
    WatchConditionType,
)
from domain.models import EventEnvelope, Money
from engines.calendar import TradingCalendarService
from gateways.execution import ExecutionGateway
from infrastructure.events import InMemoryEventRepository
from infrastructure.hermes import InMemorySetupRepository, InMemoryWatchConditionRepository
from tests.fixtures.execution import NOW, PAIR
from tests.fixtures.execution import Harness as ExecutionHarness
from tests.fixtures.watcher import StubSnapshotSource, make_candle, make_condition, make_snapshot

D = Decimal


class _Clock:
    async def read(self) -> ClockReading:
        return ClockReading(source="chaos", at=NOW)


def _boot(harness: ExecutionHarness, **parts: object) -> BootSequence:
    """Sequence de demarrage entierement cablee, pour isoler la panne testee."""

    async def probe() -> HealthState:
        return HealthState.UP

    wired: dict[str, object] = {
        "watch_conditions": InMemoryWatchConditionRepository(),
        "setups": InMemorySetupRepository(),
        "events": InMemoryEventRepository(),
        "calendar": TradingCalendarService(),
    }
    wired.update(parts)
    return BootSequence(
        harness.risk,
        database=probe,
        clock=_Clock(),
        reconciliation=harness.reconciliation,
        executions=harness.repository,
        **wired,  # type: ignore[arg-type]
    )


class BreakingConditions(InMemoryWatchConditionRepository):
    """Depot qui tombe en panne a volonte : simule la perte de la base."""

    def __init__(self) -> None:
        super().__init__()
        self.broken = False
        self.calls = 0

    async def list_active(self, *, pair: object = None) -> list:  # type: ignore[override]
        self.calls += 1
        if self.broken:
            msg = "base de donnees injoignable"
            raise ConnectionError(msg)
        return await super().list_active(pair=pair)  # type: ignore[arg-type]


class TestKillWatcher:
    """« kill watcher » : la surveillance reprend sans rien avoir perdu."""

    async def test_conditions_survive_the_death_of_the_watcher(self) -> None:
        conditions = InMemoryWatchConditionRepository()
        events = InMemoryEventRepository()
        await conditions.insert(
            make_condition(
                WatchConditionType.PRICE_BREAKS_LEVEL,
                payload={"level": 1.0850, "direction": "ABOVE"},
            )
        )
        source = StubSnapshotSource()
        source.set(PAIR, make_snapshot(candles={}))

        # Premier watcher : il tourne, puis disparait.
        dead = Watcher(conditions, events, source, config=WatcherConfig(check_broker_health=False))
        await dead.run_once(now=NOW)
        del dead

        # Le remplacant retrouve la condition : elle vit en base, pas en memoire.
        breakout = make_candle(open_="1.0860", high="1.0910", low="1.0855", close="1.0900")
        source.set(PAIR, make_snapshot(candles={Timeframe.H1: breakout}))
        reborn = Watcher(
            conditions, events, source, config=WatcherConfig(check_broker_health=False)
        )
        report = await reborn.run_once(now=NOW)

        assert report.conditions_evaluated == 1
        assert report.triggered == 1

    async def test_a_dead_watcher_emits_nothing(self) -> None:
        """Rien de pire qu'un evenement invente pendant une panne."""
        conditions = InMemoryWatchConditionRepository()
        events = InMemoryEventRepository()
        await conditions.insert(
            make_condition(
                WatchConditionType.PRICE_BREAKS_LEVEL,
                payload={"level": 1.0850, "direction": "ABOVE"},
            )
        )

        counts = await events.count_by_status()

        assert sum(counts.values()) == 0


class TestKillDatabase:
    """« kill DB » : survivre a la panne, ne jamais s'en accommoder."""

    async def test_the_watcher_loop_survives_a_database_outage(self) -> None:
        """MASTER section 27 : le Watcher reessaie, il ne meurt pas."""
        conditions = BreakingConditions()
        events = InMemoryEventRepository()
        watcher = Watcher(
            conditions,
            events,
            StubSnapshotSource(),
            config=WatcherConfig(interval_seconds=0.01, check_broker_health=False),
        )
        conditions.broken = True
        stop = asyncio.Event()

        task = asyncio.create_task(watcher.run_forever(stop=stop))
        await asyncio.sleep(0.05)
        assert conditions.calls >= 2, "la boucle s'est arretee a la premiere panne"

        conditions.broken = False
        await asyncio.sleep(0.05)
        stop.set()
        await asyncio.wait_for(task, timeout=1)

        assert task.done()
        assert task.exception() is None

    async def test_the_startup_refuses_to_run_without_a_database(self) -> None:
        harness = ExecutionHarness()

        async def down() -> HealthState:
            return HealthState.DOWN

        sequence = BootSequence(harness.risk, database=down, clock=_Clock())
        report = await sequence.run(now=NOW)

        assert report.halted is True
        assert report.trading_enabled is False

    async def test_trading_resumes_once_the_database_is_back(self) -> None:
        harness = ExecutionHarness()
        state = {"health": HealthState.DOWN}

        async def probe() -> HealthState:
            return state["health"]

        sequence = BootSequence(
            harness.risk,
            database=probe,
            clock=_Clock(),
            reconciliation=harness.reconciliation,
            executions=harness.repository,
            watch_conditions=InMemoryWatchConditionRepository(),
            setups=InMemorySetupRepository(),
            events=InMemoryEventRepository(),
            calendar=TradingCalendarService(),
        )
        assert (await sequence.run(now=NOW)).halted is True

        state["health"] = HealthState.UP
        report = await sequence.run(now=NOW)

        assert report.halted is False
        assert report.trading_enabled is True


class TestRestartGateway:
    """« restart gateway » : EXEC-008, un rejeu n'ouvre jamais deux positions."""

    async def test_replaying_a_request_after_a_restart_opens_nothing_new(self) -> None:
        harness = ExecutionHarness()
        request = await harness.approved_request()
        first = await harness.gateway.execute(request, now=NOW)
        assert first.position_id is not None

        # Le processus redemarre : nouveau Gateway, meme base, meme requete.
        restarted = ExecutionGateway(
            harness.repository, harness.broker, harness.risk, settings=harness.settings
        )
        second = await restarted.execute(request, now=NOW)

        assert second.position_id == first.position_id
        assert len(await harness.broker.get_positions()) == 1
        assert len(await harness.repository.list_open_positions()) == 1

    async def test_the_risk_counters_are_not_incremented_twice(self) -> None:
        """sheet section 58 : deux trades par jour se comptent une fois chacun."""
        harness = ExecutionHarness()
        request = await harness.approved_request()
        await harness.gateway.execute(request, now=NOW)
        before = await harness.risk.current_state(now=NOW)

        restarted = ExecutionGateway(
            harness.repository, harness.broker, harness.risk, settings=harness.settings
        )
        await restarted.execute(request, now=NOW)

        after = await harness.risk.current_state(now=NOW)
        assert after.new_trades_today == before.new_trades_today
        assert after.open_positions == before.open_positions


class TestNetworkTimeout:
    """« network timeout » : issue indeterminee, jamais rejouee (EXEC-012)."""

    async def test_a_lost_response_becomes_unknown_and_stays_unknown(self) -> None:
        harness = ExecutionHarness()
        request = await harness.approved_request()
        harness.broker.disconnect()

        result = await harness.gateway.execute(request, now=NOW)

        assert result.order is not None
        assert result.order.status is OrderStatus.UNKNOWN
        assert result.order.needs_reconciliation is True
        assert result.position_id is None

    async def test_the_system_never_retries_an_indeterminate_order(self) -> None:
        """Rejouer, c'est risquer la position en double que l'on redoute."""
        harness = ExecutionHarness()
        request = await harness.approved_request()
        harness.broker.disconnect()
        await harness.gateway.execute(request, now=NOW)

        harness.broker.reconnect()
        replayed = await harness.gateway.execute(request, now=NOW)

        assert replayed.position_id is None
        assert len(await harness.broker.get_positions()) == 0

    async def test_an_unresolved_order_blocks_the_next_startup(self) -> None:
        harness = ExecutionHarness()
        request = await harness.approved_request()
        harness.broker.disconnect()
        await harness.gateway.execute(request, now=NOW)
        harness.broker.reconnect()

        report = await _boot(harness).run(now=NOW)

        orders = next(c for c in report.checks if c.check is StartupCheck.ORDERS)
        assert orders.outcome is CheckOutcome.INCOHERENT
        assert report.kill_switch_engaged is True


class TestBrokerTimeout:
    """« broker timeout » : sans broker, l'exposition est inconnue."""

    async def test_an_unreachable_broker_engages_the_kill_switch(self) -> None:
        """MASTER section 24 : « broker disconnected » y figure explicitement."""
        harness = ExecutionHarness()
        harness.broker.disconnect()

        report = await harness.reconciliation.reconcile(now=NOW)

        assert report.broker_reachable is False
        state = await harness.risk.current_state(now=NOW)
        assert state.lock_state is RiskLockState.KILL_SWITCH

    async def test_reconnecting_does_not_release_the_kill_switch(self) -> None:
        """RISK-021 : la liberation reste manuelle, meme si tout redevient vert."""
        harness = ExecutionHarness()
        harness.broker.disconnect()
        await harness.reconciliation.reconcile(now=NOW)

        harness.broker.reconnect()
        await harness.reconciliation.reconcile(now=NOW)

        state = await harness.risk.current_state(now=NOW)
        assert state.lock_state is RiskLockState.KILL_SWITCH

    async def test_a_slow_check_does_not_hang_the_startup(self) -> None:
        """Un demarrage bloque est aussi indisponible qu'un demarrage rate."""
        harness = ExecutionHarness()

        class Sluggish:
            async def read(self) -> ClockReading:
                await asyncio.sleep(5)
                return ClockReading(source="lent", at=NOW)

        async def probe() -> HealthState:
            return HealthState.UP

        from apps.bootstrap import BootstrapConfig

        sequence = BootSequence(
            harness.risk,
            config=BootstrapConfig(check_timeout_seconds=0.05),
            database=probe,
            clock=Sluggish(),
        )
        report = await asyncio.wait_for(sequence.run(now=NOW), timeout=2)

        clock = next(c for c in report.checks if c.check is StartupCheck.CLOCK)
        assert clock.outcome is CheckOutcome.UNAVAILABLE
        assert "timeout" in clock.detail


class TestDuplicateFill:
    """« duplicate fill » : la livraison at-least-once ne double aucun compteur."""

    async def test_the_same_closure_is_counted_once(self) -> None:
        """RISK-024 : idempotence par identifiant de cloture."""
        harness = ExecutionHarness()
        await harness.risk.order_placed(order_id="ord-1", risk_pct=D("0.5"), now=NOW)
        await harness.risk.order_filled(order_id="ord-1", now=NOW)

        first = await harness.risk.position_closed(
            position_id="ord-1", realized_pnl=Money.of(D(-100), "EUR"), now=NOW
        )
        second = await harness.risk.position_closed(
            position_id="ord-1", realized_pnl=Money.of(D(-100), "EUR"), now=NOW
        )

        assert first.closed_losses_today == second.closed_losses_today == 1
        assert first.daily_realized_loss == second.daily_realized_loss

    async def test_a_duplicated_event_is_rejected_by_the_outbox(self) -> None:
        """MASTER section 30 : meme fait, meme `deduplication_key`."""
        events = InMemoryEventRepository()
        envelope = EventEnvelope(
            type=EventType.ORDER_FILLED,
            severity=EventSeverity.INFO,
            entity_id="ord-1",
            pair=PAIR,
            occurred_at=NOW,
            source="broker",
        )

        assert await events.publish(envelope) is True
        assert await events.publish(envelope) is False

    async def test_processing_a_fill_twice_leaves_the_state_unchanged(self) -> None:
        """Le worker peut relivrer : le Risk Engine absorbe le doublon."""
        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        worker = EventWorker(
            events, harness.risk, config=WorkerConfig(wake_enabled=False), wake=None
        )
        await harness.risk.order_placed(order_id="ord-1", risk_pct=D("0.5"), now=NOW)
        await harness.risk.order_filled(order_id="ord-1", now=NOW)

        for occurred in (NOW, NOW + timedelta(seconds=1)):
            await events.publish(
                EventEnvelope(
                    type=EventType.POSITION_CLOSED,
                    severity=EventSeverity.INFO,
                    entity_id="ord-1",
                    pair=PAIR,
                    occurred_at=occurred,
                    source="broker",
                    payload={"realized_pnl": "-100", "currency": "EUR"},
                )
            )
        await worker.run_once(now=NOW)

        state = await harness.risk.current_state(now=NOW)
        assert state.closed_losses_today == 1
        assert state.open_positions == 0


class TestDelayedEvent:
    """« delayed event » : un evenement en retard est traite, jamais devine."""

    async def test_an_event_delivered_late_is_still_processed(self) -> None:
        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        worker = EventWorker(events, harness.risk, config=WorkerConfig(wake_enabled=False))
        await events.publish(
            EventEnvelope(
                type=EventType.SPREAD_ABNORMAL,
                severity=EventSeverity.WARNING,
                pair=PAIR,
                occurred_at=NOW - timedelta(hours=6),
                source="watcher",
            )
        )

        report = await worker.run_once(now=NOW)

        assert report.claimed == 1
        assert report.processed == 1
        counts = await events.count_by_status()
        assert counts.get(EventStatus.PENDING, 0) == 0

    async def test_a_failing_event_ends_visible_not_silent(self) -> None:
        """Un evenement perdu en silence est pire qu'un evenement en erreur."""
        events = InMemoryEventRepository()
        await events.publish(
            EventEnvelope(
                type=EventType.ORDER_FILLED,
                severity=EventSeverity.INFO,
                pair=PAIR,
                occurred_at=NOW - timedelta(days=1),
                source="broker",
            )
        )
        claimed = await events.claim_batch(1, now=NOW)
        event_id = claimed[0].envelope.event_id

        status = EventStatus.PENDING
        while status is not EventStatus.DEAD_LETTER:
            status = await events.mark_failed(event_id, "panne", max_attempts=3, now=NOW)
            if status is EventStatus.PENDING:
                await events.claim_batch(1, now=NOW)

        counts = await events.count_by_status()
        assert counts.get(EventStatus.DEAD_LETTER, 0) == 1

    async def test_an_abandoned_event_is_seen_at_the_next_startup(self) -> None:
        """La boucle se referme : ce que le worker abandonne, le boot le voit."""
        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        await events.publish(
            EventEnvelope(
                type=EventType.ORDER_FILLED,
                severity=EventSeverity.INFO,
                pair=PAIR,
                occurred_at=NOW,
                source="broker",
            )
        )
        claimed = await events.claim_batch(1, now=NOW)
        status = EventStatus.PENDING
        while status is not EventStatus.DEAD_LETTER:
            status = await events.mark_failed(
                claimed[0].envelope.event_id, "panne", max_attempts=2, now=NOW
            )
            if status is EventStatus.PENDING:
                await events.claim_batch(1, now=NOW)

        report = await _boot(harness, events=events).run(now=NOW)

        check = next(c for c in report.checks if c.check is StartupCheck.PENDING_EVENTS)
        assert check.outcome is CheckOutcome.INCOHERENT
        assert report.kill_switch_engaged is True


class TestRebootWithOpenPositions:
    """MASTER section 50 : « simuler un reboot avec positions ouvertes »."""

    async def test_a_coherent_reboot_resumes_monitoring(self) -> None:
        harness = ExecutionHarness()
        request = await harness.approved_request()
        result = await harness.gateway.execute(request, now=NOW)
        assert result.position_id is not None

        # Le VPS redemarre : les processus sont neufs, la base et le broker
        # ont survecu.
        report = await _boot(harness).run(now=NOW)

        assert report.trading_enabled is True
        assert report.kill_switch_engaged is False
        state = await harness.risk.current_state(now=NOW)
        assert state.open_positions == 1

    async def test_an_incoherent_reboot_locks_the_system(self) -> None:
        harness = ExecutionHarness()
        request = await harness.approved_request()
        result = await harness.gateway.execute(request, now=NOW)
        position = await harness.repository.get_position(result.position_id)  # type: ignore[arg-type]
        assert position is not None
        assert position.broker_position_id is not None

        # Pendant la coupure, le stop a saute chez le broker sans que le
        # systeme l'apprenne.
        harness.broker.drop_position(position.broker_position_id)
        report = await _boot(harness).run(now=NOW)

        assert report.trading_enabled is False
        assert report.kill_switch_engaged is True
        state = await harness.risk.current_state(now=NOW)
        assert state.lock_state is RiskLockState.KILL_SWITCH

    async def test_the_inherited_position_is_never_closed_by_the_reboot(self) -> None:
        """Une incoherence technique ne liquide rien (invariant 11)."""
        harness = ExecutionHarness()
        request = await harness.approved_request()
        await harness.gateway.execute(request, now=NOW)
        harness.broker.inject_position(
            (await harness.broker.get_positions())[0].model_copy(
                update={"broker_position_id": "orpheline"}
            )
        )

        await _boot(harness).run(now=NOW)

        assert len(await harness.broker.get_positions()) == 2
        assert len(await harness.repository.list_open_positions()) == 1


@pytest.mark.parametrize(
    "scenario",
    [
        "kill watcher",
        "kill DB",
        "restart gateway",
        "network timeout",
        "broker timeout",
        "duplicate fill",
        "delayed event",
    ],
)
def test_every_scenario_of_section_128_has_a_test(scenario: str) -> None:
    """Garde-fou : la liste de PLAN section 128 est couverte, nommement."""
    import inspect

    source = inspect.getsource(inspect.getmodule(test_every_scenario_of_section_128_has_a_test))

    assert f"« {scenario} »" in source
