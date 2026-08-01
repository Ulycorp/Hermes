"""Scheduler (phase 9 — MASTER section 15, FONCTIONNEMENT section 8).

L'audit de la phase 0 a classe `cron / scheduler` en `NOT_SUPPORTED` : ce
service est un processus Python autonome. Ces tests verifient qu'il declenche
sans jamais decider.
"""

from datetime import UTC, date, datetime, timedelta

from apps.scheduler import (
    PHASE_MILESTONES,
    Scheduler,
    SchedulerConfig,
    milestone_deduplication_key,
)
from domain.enums import EventType, SetupState, TradingPhase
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
        assert len(events.of_type(EventType.SETUP_EXPIRED)) == 1


class TestDailyCycle:
    async def test_without_a_trigger_no_cycle_is_ever_started(self) -> None:
        """P7-001 : aucune invocation reelle n'a encore ete validee.

        Le garde-fou est **structurel** et non un drapeau : sans declencheur
        injecte, il n'existe aucun chemin vers Hermes. `apps/runtime.py` passe
        `trigger=None`, ce qui rend l'absence de reveil impossible a annuler
        par configuration — et le plan d'enrichissement interdit precisement
        d'ajouter un drapeau metier (section 1).
        """
        harness = ExecutionHarness()
        scheduler = Scheduler(
            harness.risk,
            InMemoryEventRepository(),
            trigger=None,
            config=SchedulerConfig(pairs=(PAIR,)),
        )

        report = await scheduler.tick(now=datetime(2026, 8, 3, 5, 0, tzinfo=UTC))

        assert report.cycles_triggered == 0

    async def test_the_cycle_fires_at_the_morning_brief_milestone(self) -> None:
        """Le declencheur n'est plus une heure UTC fixe mais un jalon du calendrier.

        07h00 Paris vaut 05:00 UTC en ete et 06:00 en hiver : un cron UTC se
        serait trompe d'une heure la moitie de l'annee (plan section 13.4).
        """
        harness = ExecutionHarness()
        trigger = RecordingTrigger()
        scheduler = Scheduler(
            harness.risk,
            InMemoryEventRepository(),
            trigger=trigger,
            config=SchedulerConfig(pairs=(PAIR,)),
        )
        brief = datetime(2026, 8, 3, 5, 0, tzinfo=UTC)

        before = await scheduler.tick(now=brief - timedelta(minutes=1))
        at_milestone = await scheduler.tick(now=brief)
        again = await scheduler.tick(now=brief + timedelta(hours=2))

        assert before.cycles_triggered == 0
        assert at_milestone.cycles_triggered == 1
        assert again.cycles_triggered == 0
        assert trigger.calls == [(str(PAIR), "MORNING_BRIEF_DUE")]

    async def test_a_locked_day_skips_the_cycle(self) -> None:
        """PLAN section 154 : ne pas bruler des jetons pour un refus certain."""
        harness = ExecutionHarness()
        await harness.risk.set_kill_switch(engaged=True, reason="incident", now=NOW)
        trigger = RecordingTrigger()
        scheduler = Scheduler(
            harness.risk,
            InMemoryEventRepository(),
            trigger=trigger,
            config=SchedulerConfig(pairs=(PAIR,)),
        )

        report = await scheduler.tick(now=datetime(2026, 8, 3, 5, 0, tzinfo=UTC))

        assert report.cycles_triggered == 0
        assert trigger.calls == []


class TestMilestones:
    """Plan sections 13.1 et 13.3 : des jalons dedupliques, pas un cron."""

    def test_the_deduplication_key_carries_the_logical_day(self) -> None:
        """Ancrer la cle sur la date UTC republierait le jalon apres minuit."""
        key = milestone_deduplication_key(
            EventType.ASIA_RANGE_FINALIZED, date(2026, 8, 3), pair=PAIR
        )

        assert key == "ASIA_RANGE_FINALIZED:EUR_USD:2026-08-03"

    def test_a_global_milestone_has_no_pair(self) -> None:
        key = milestone_deduplication_key(EventType.TRADING_DAY_RESET, date(2026, 8, 3))

        assert key == "TRADING_DAY_RESET:GLOBAL:2026-08-03"

    def test_every_milestone_event_is_routed(self) -> None:
        """Un jalon emis sans politique de routage part en echec silencieux."""
        from apps.event_worker.policy import ROUTING

        for events in PHASE_MILESTONES.values():
            for event in events:
                assert event in ROUTING, event.value

    def test_friday_closes_the_day_and_reviews_the_week(self) -> None:
        """Supprimer le journal du vendredi perdrait un cinquieme des refus."""
        friday = PHASE_MILESTONES[TradingPhase.WEEKLY_REVIEW]

        assert EventType.DAILY_JOURNAL_DUE in friday
        assert EventType.WEEKLY_REVIEW_DUE in friday
