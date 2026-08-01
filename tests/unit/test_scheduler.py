"""Scheduler (phase 9 — MASTER section 15, FONCTIONNEMENT section 8).

L'audit de la phase 0 a classe `cron / scheduler` en `NOT_SUPPORTED` : ce
service est un processus Python autonome. Ces tests verifient qu'il declenche
sans jamais decider.
"""

from datetime import UTC, datetime, timedelta

from apps.scheduler import Scheduler, SchedulerConfig, next_daily_cycle
from domain.enums import EventType, SetupState
from domain.models import Setup
from infrastructure.events import InMemoryEventRepository
from infrastructure.hermes import InMemorySetupRepository
from tests.fixtures.execution import NOW, PAIR, VERSIONS
from tests.fixtures.execution import Harness as ExecutionHarness


class RecordingTrigger:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, pair: object, *, trigger: str, now: object) -> bool:
        self.calls.append((str(pair), trigger))
        return True


class TestDailyReset:
    async def test_the_tick_provokes_the_daily_state(self) -> None:
        harness = ExecutionHarness()
        scheduler = Scheduler(harness.risk, InMemoryEventRepository())

        report = await scheduler.tick(now=NOW)

        assert report.daily_reset is True


class TestReconciliation:
    async def test_reconciliation_runs_on_the_configured_period(self) -> None:
        """P5-001 : la reconciliation periodique manquait a la phase 5."""
        harness = ExecutionHarness()
        scheduler = Scheduler(
            harness.risk,
            InMemoryEventRepository(),
            config=SchedulerConfig(reconcile_every_minutes=15),
            reconciliation=harness.reconciliation,
        )

        first = await scheduler.tick(now=NOW)
        immediate = await scheduler.tick(now=NOW + timedelta(minutes=1))
        later = await scheduler.tick(now=NOW + timedelta(minutes=20))

        assert first.reconciled is True
        assert immediate.reconciled is False  # trop tot
        assert later.reconciled is True

    async def test_a_discrepancy_is_reported(self) -> None:
        from decimal import Decimal

        from domain.enums import Direction
        from domain.models import BrokerPosition, Price

        harness = ExecutionHarness()
        harness.broker.inject_position(
            BrokerPosition(
                broker_position_id="fantome",
                pair=PAIR,
                direction=Direction.LONG,
                quantity=Decimal(1000),
                entry_price=Price(Decimal("1.0800")),
                opened_at=NOW,
            )
        )
        scheduler = Scheduler(
            harness.risk, InMemoryEventRepository(), reconciliation=harness.reconciliation
        )

        report = await scheduler.tick(now=NOW)

        assert report.discrepancies == 1


class TestSetupExpiry:
    async def test_an_expired_setup_emits_an_event(self) -> None:
        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        setups = InMemorySetupRepository()
        await setups.save(
            Setup(
                source="test",
                pair=PAIR,
                direction="LONG",
                state=SetupState.TECHNICAL_WAIT,
                strategy_versions=VERSIONS,
                expires_at=NOW - timedelta(hours=1),
            )
        )
        scheduler = Scheduler(harness.risk, events, setups=setups)

        report = await scheduler.tick(now=NOW)

        assert report.setups_expired == 1
        assert len(events.of_type(EventType.SETUP_EXPIRED)) == 1

    async def test_a_live_setup_is_left_alone(self) -> None:
        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        setups = InMemorySetupRepository()
        await setups.save(
            Setup(
                source="test",
                pair=PAIR,
                direction="LONG",
                state=SetupState.TECHNICAL_WAIT,
                strategy_versions=VERSIONS,
                expires_at=NOW + timedelta(hours=4),
            )
        )
        scheduler = Scheduler(harness.risk, events, setups=setups)

        report = await scheduler.tick(now=NOW)

        assert report.setups_expired == 0

    async def test_the_same_expiry_is_not_emitted_twice(self) -> None:
        harness = ExecutionHarness()
        events = InMemoryEventRepository()
        setups = InMemorySetupRepository()
        await setups.save(
            Setup(
                source="test",
                pair=PAIR,
                direction="LONG",
                state=SetupState.TECHNICAL_WAIT,
                strategy_versions=VERSIONS,
                expires_at=NOW - timedelta(hours=1),
            )
        )
        scheduler = Scheduler(
            harness.risk, events, setups=setups, config=SchedulerConfig(expiry_sweep_minutes=1)
        )

        await scheduler.tick(now=NOW)
        second = await scheduler.tick(now=NOW + timedelta(minutes=5))

        assert second.setups_expired == 0  # deduplication de l'outbox
        assert len(events) == 1


class TestDailyCycle:
    async def test_the_cycle_is_disabled_by_default(self) -> None:
        """P7-001 : aucune invocation reelle n'a encore ete validee."""
        harness = ExecutionHarness()
        trigger = RecordingTrigger()
        scheduler = Scheduler(
            harness.risk,
            InMemoryEventRepository(),
            trigger=trigger,
            config=SchedulerConfig(pairs=(PAIR,)),
        )

        report = await scheduler.tick(now=NOW)

        assert report.cycles_triggered == 0
        assert trigger.calls == []

    async def test_when_enabled_it_triggers_once_a_day(self) -> None:
        harness = ExecutionHarness()
        trigger = RecordingTrigger()
        scheduler = Scheduler(
            harness.risk,
            InMemoryEventRepository(),
            trigger=trigger,
            config=SchedulerConfig(pairs=(PAIR,), daily_cycle_enabled=True, daily_cycle_hour_utc=7),
        )

        first = await scheduler.tick(now=NOW)
        again = await scheduler.tick(now=NOW + timedelta(hours=2))

        assert first.cycles_triggered == 1
        assert again.cycles_triggered == 0
        assert trigger.calls == [(str(PAIR), "DAILY_CYCLE")]

    async def test_a_locked_day_skips_the_cycle(self) -> None:
        """PLAN section 154 : ne pas bruler des jetons pour un refus certain."""
        harness = ExecutionHarness()
        await harness.risk.set_kill_switch(engaged=True, reason="incident", now=NOW)
        trigger = RecordingTrigger()
        scheduler = Scheduler(
            harness.risk,
            InMemoryEventRepository(),
            trigger=trigger,
            config=SchedulerConfig(pairs=(PAIR,), daily_cycle_enabled=True),
        )

        report = await scheduler.tick(now=NOW)

        assert report.cycles_triggered == 0
        assert trigger.calls == []


class TestHelpers:
    def test_next_daily_cycle_rolls_over_midnight(self) -> None:
        after = datetime(2026, 8, 3, 9, 0, tzinfo=UTC)

        assert next_daily_cycle(after, hour_utc=7) == datetime(2026, 8, 4, 7, 0, tzinfo=UTC)

    def test_next_daily_cycle_stays_today_when_still_ahead(self) -> None:
        after = datetime(2026, 8, 3, 5, 0, tzinfo=UTC)

        assert next_daily_cycle(after, hour_utc=7) == datetime(2026, 8, 3, 7, 0, tzinfo=UTC)
