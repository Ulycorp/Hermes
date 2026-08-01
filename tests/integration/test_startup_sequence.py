"""Sequence de demarrage (phase 15 — PLAN section 123, FONCTIONNEMENT sections 7 et 39).

Ce qui est verifie ici est la promesse centrale du redemarrage : le systeme
ne se declare pret que s'il a **constate** que son etat est coherent, et il
engage le kill switch des qu'il constate le contraire.
"""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from apps.bootstrap import (
    BootSequence,
    BootstrapConfig,
    CheckOutcome,
    ClockReading,
    StartupCheck,
    StartupReport,
    render_startup_report,
)
from domain.enums import (
    Direction,
    EventSeverity,
    EventStatus,
    EventType,
    HealthState,
    RiskLockState,
    SetupState,
)
from domain.models import BrokerPosition, EventEnvelope, Price, Setup
from engines.calendar import TradingCalendarService
from infrastructure.events import InMemoryEventRepository
from infrastructure.hermes import (
    InMemorySetupRepository,
    InMemoryWatchConditionRepository,
)
from tests.fixtures.execution import NOW, PAIR, VERSIONS
from tests.fixtures.execution import Harness as ExecutionHarness

D = Decimal


class FixedClock:
    """Horloge de reference deterministe."""

    def __init__(self, at: datetime, *, source: str = "test") -> None:
        self._at = at
        self._source = source

    async def read(self) -> ClockReading:
        return ClockReading(source=self._source, at=self._at)


class ExplodingClock:
    async def read(self) -> ClockReading:
        msg = "horloge de reference injoignable"
        raise ConnectionError(msg)


class Boot:
    """Assemble une sequence de demarrage sur des dependances en memoire."""

    def __init__(
        self,
        *,
        database: HealthState = HealthState.UP,
        clock: object | None = None,
        config: BootstrapConfig | None = None,
        wire_broker: bool = True,
        wire_calendar: bool = True,
    ) -> None:
        self.execution = ExecutionHarness()
        self.events = InMemoryEventRepository()
        self.setups = InMemorySetupRepository()
        self.watch_conditions = InMemoryWatchConditionRepository()
        self._database_state = database

        async def probe() -> HealthState:
            return self._database_state

        self.sequence = BootSequence(
            self.execution.risk,
            config=config,
            database=probe,
            clock=clock,  # type: ignore[arg-type]
            reconciliation=self.execution.reconciliation if wire_broker else None,
            executions=self.execution.repository,
            watch_conditions=self.watch_conditions,
            setups=self.setups,
            events=self.events,
            calendar=TradingCalendarService() if wire_calendar else None,
        )

    async def with_open_position(self) -> str:
        """Ouvre une position reelle, coherente des deux cotes."""
        request = await self.execution.approved_request()
        result = await self.execution.gateway.execute(request, now=NOW)
        assert result.position_id is not None
        position = await self.execution.repository.get_position(result.position_id)
        assert position is not None
        assert position.broker_position_id is not None
        return position.broker_position_id


def _outcome(report: StartupReport, check: StartupCheck) -> CheckOutcome:
    found = [c for c in report.checks if c.check is check]
    assert found, f"verification {check.value} absente du bilan"
    return found[0].outcome


@pytest.fixture
async def boot() -> Boot:
    return Boot(clock=FixedClock(NOW))


class TestNominalStartup:
    """Le cas heureux : tout concorde, le trading est autorise."""

    async def test_a_clean_system_enables_trading(self, boot: Boot) -> None:
        report = await boot.sequence.run(now=NOW)

        assert report.trading_enabled is True
        assert report.kill_switch_engaged is False
        assert report.halted is False
        assert report.failures == ()

    async def test_every_check_of_section_123_is_executed(self, boot: Boot) -> None:
        """PLAN section 123 enumere sept verifications : aucune n'est sautee."""
        report = await boot.sequence.run(now=NOW)

        executed = {check.check for check in report.checks}
        assert executed == set(StartupCheck)

    async def test_a_reboot_with_an_open_position_resumes(self, boot: Boot) -> None:
        """FONCTIONNEMENT section 39 : « si coherent : resume monitoring »."""
        await boot.with_open_position()

        report = await boot.sequence.run(now=NOW)

        assert report.trading_enabled is True
        assert _outcome(report, StartupCheck.POSITIONS) is CheckOutcome.OK
        assert _outcome(report, StartupCheck.RISK_STATE) is CheckOutcome.OK

    async def test_the_sequence_is_repeatable(self, boot: Boot) -> None:
        """Un redemarrage en boucle ne doit pas degrader l'etat."""
        first = await boot.sequence.run(now=NOW)
        second = await boot.sequence.run(now=NOW)

        assert first.trading_enabled == second.trading_enabled is True
        assert second.kill_switch_engaged is False


class TestDatabaseIsFoundational:
    """Sans base, ni verification ni kill switch ne sont possibles."""

    async def test_a_down_database_halts_the_startup(self) -> None:
        built = Boot(database=HealthState.DOWN, clock=FixedClock(NOW))

        report = await built.sequence.run(now=NOW)

        assert report.halted is True
        assert report.trading_enabled is False
        assert report.checks == report.checks[:1]

    async def test_it_does_not_pretend_to_have_engaged_the_kill_switch(self) -> None:
        """Se declarer verrouille sans pouvoir l'ecrire serait un mensonge."""
        built = Boot(database=HealthState.DOWN, clock=FixedClock(NOW))

        report = await built.sequence.run(now=NOW)

        assert report.kill_switch_engaged is False
        state = await built.execution.risk.current_state(now=NOW)
        assert state.kill_switch_engaged is False


class TestClockSynchronisation:
    """PLAN section 126 : une horloge fausse invalide toutes les dates."""

    async def test_a_drift_beyond_the_tolerance_is_an_incoherence(self) -> None:
        built = Boot(
            clock=FixedClock(NOW + timedelta(seconds=90)),
            config=BootstrapConfig(max_clock_drift_seconds=2.0),
        )

        report = await built.sequence.run(now=NOW)

        assert _outcome(report, StartupCheck.CLOCK) is CheckOutcome.INCOHERENT
        assert report.kill_switch_engaged is True
        assert report.trading_enabled is False

    async def test_a_drift_within_the_tolerance_passes(self) -> None:
        built = Boot(
            clock=FixedClock(NOW + timedelta(seconds=1)),
            config=BootstrapConfig(max_clock_drift_seconds=30.0),
        )

        report = await built.sequence.run(now=NOW)

        assert _outcome(report, StartupCheck.CLOCK) is CheckOutcome.OK

    async def test_an_unreachable_clock_blocks_without_a_kill_switch(self) -> None:
        """Ignorer n'est pas constater : pas d'incoherence, donc pas de verrou."""
        built = Boot(clock=ExplodingClock())

        report = await built.sequence.run(now=NOW)

        assert _outcome(report, StartupCheck.CLOCK) is CheckOutcome.UNAVAILABLE
        assert report.trading_enabled is False
        assert report.kill_switch_engaged is False

    async def test_an_unconfigured_clock_is_skipped_and_still_blocks(self) -> None:
        built = Boot(clock=None)

        report = await built.sequence.run(now=NOW)

        assert _outcome(report, StartupCheck.CLOCK) is CheckOutcome.SKIPPED
        assert report.trading_enabled is False
        assert report.kill_switch_engaged is False


class TestBrokerReconciliation:
    """FONCTIONNEMENT section 39 : « sinon : KILL_SWITCH »."""

    async def test_a_position_missing_at_the_broker_engages_the_kill_switch(
        self, boot: Boot
    ) -> None:
        broker_id = await boot.with_open_position()
        boot.execution.broker.drop_position(broker_id)

        report = await boot.sequence.run(now=NOW)

        assert _outcome(report, StartupCheck.POSITIONS) is CheckOutcome.INCOHERENT
        assert report.kill_switch_engaged is True
        assert report.trading_enabled is False

    async def test_a_position_unknown_locally_engages_the_kill_switch(self, boot: Boot) -> None:
        """Exposition non maitrisee : le pire cas d'un reboot."""
        boot.execution.broker.inject_position(
            BrokerPosition(
                broker_position_id="orpheline-1",
                pair=PAIR,
                direction=Direction.LONG,
                quantity=D(50000),
                entry_price=Price(D("1.0800")),
                opened_at=NOW,
            )
        )

        report = await boot.sequence.run(now=NOW)

        assert _outcome(report, StartupCheck.POSITIONS) is CheckOutcome.INCOHERENT
        assert report.kill_switch_engaged is True

    async def test_an_unreachable_broker_blocks_trading(self, boot: Boot) -> None:
        boot.execution.broker.disconnect()

        report = await boot.sequence.run(now=NOW)

        assert _outcome(report, StartupCheck.BROKER) is CheckOutcome.UNAVAILABLE
        assert _outcome(report, StartupCheck.POSITIONS) is CheckOutcome.UNAVAILABLE
        assert report.trading_enabled is False

    async def test_an_unwired_broker_is_skipped_not_invented(self) -> None:
        built = Boot(clock=FixedClock(NOW), wire_broker=False)

        report = await built.sequence.run(now=NOW)

        assert _outcome(report, StartupCheck.BROKER) is CheckOutcome.SKIPPED
        assert report.trading_enabled is False
        assert report.kill_switch_engaged is False


class TestRiskStateReconstruction:
    """PLAN section 123 : « risk state reconstructed »."""

    async def test_an_inherited_kill_switch_survives_the_reboot(self, boot: Boot) -> None:
        """sheet section 57 : le verrou est collant, y compris au demarrage."""
        await boot.execution.risk.set_kill_switch(
            engaged=True, reason="incident anterieur", now=NOW - timedelta(hours=1)
        )

        report = await boot.sequence.run(now=NOW)

        assert report.kill_switch_engaged is True
        assert report.trading_enabled is False
        assert _outcome(report, StartupCheck.RISK_STATE) is CheckOutcome.UNAVAILABLE

    async def test_the_reboot_never_releases_the_kill_switch(self, boot: Boot) -> None:
        """RISK-021 : la liberation reste manuelle et confirmee."""
        await boot.execution.risk.set_kill_switch(engaged=True, reason="incident", now=NOW)

        await boot.sequence.run(now=NOW)

        state = await boot.execution.risk.current_state(now=NOW)
        assert state.lock_state is RiskLockState.KILL_SWITCH

    async def test_a_counter_disagreeing_with_the_inventory_is_an_incoherence(
        self, boot: Boot
    ) -> None:
        """Les plafonds de sheet section 58 se calculent sur ce compteur.

        Scenario : un ordre execute chez le broker dont le Gateway n'a jamais
        enregistre la position — exactement ce qu'une coupure entre le fill
        et la persistance produirait.
        """
        await boot.execution.risk.order_placed(order_id="fantome", risk_pct=D("0.5"), now=NOW)
        await boot.execution.risk.order_filled(order_id="fantome", now=NOW)

        report = await boot.sequence.run(now=NOW)

        risk_check = next(c for c in report.checks if c.check is StartupCheck.RISK_STATE)
        assert risk_check.outcome is CheckOutcome.INCOHERENT
        assert report.kill_switch_engaged is True


class TestInheritedWork:
    """FONCTIONNEMENT section 7 : setups actifs, WatchConditions, evenements."""

    async def test_active_setups_are_counted_not_cancelled(self, boot: Boot) -> None:
        setup = Setup(
            source="test",
            pair=PAIR,
            direction=Direction.LONG,
            strategy_versions=VERSIONS,
            state=SetupState.TECHNICAL_WAIT,
            expires_at=NOW - timedelta(hours=2),
        )
        await boot.setups.save(setup)

        report = await boot.sequence.run(now=NOW)

        check = next(c for c in report.checks if c.check is StartupCheck.SETUPS)
        assert check.outcome is CheckOutcome.OK
        assert check.observed == {"active": "1", "expired": "1"}
        stored = await boot.setups.get(setup.id)
        assert stored is not None
        assert stored.state is SetupState.TECHNICAL_WAIT

    async def test_watch_conditions_are_restored_from_the_database(self, boot: Boot) -> None:
        report = await boot.sequence.run(now=NOW)

        check = next(c for c in report.checks if c.check is StartupCheck.WATCH_CONDITIONS)
        assert check.outcome is CheckOutcome.OK
        assert check.observed == {"active": "0"}

    async def test_pending_events_do_not_block_the_startup(self, boot: Boot) -> None:
        """Le worker les drainera : en attente n'est pas abandonne."""
        await boot.events.publish(
            EventEnvelope(
                type=EventType.PRICE_ZONE_ENTERED,
                severity=EventSeverity.INFO,
                pair=PAIR,
                occurred_at=NOW,
                source="test",
            )
        )

        report = await boot.sequence.run(now=NOW)

        assert _outcome(report, StartupCheck.PENDING_EVENTS) is CheckOutcome.OK
        assert report.trading_enabled is True

    async def test_an_abandoned_event_is_critical_by_default(self, boot: Boot) -> None:
        """Un `ORDER_FILLED` abandonne serait une exposition jamais comptee."""
        await _dead_letter(boot)

        report = await boot.sequence.run(now=NOW)

        assert _outcome(report, StartupCheck.PENDING_EVENTS) is CheckOutcome.INCOHERENT
        assert report.kill_switch_engaged is True

    async def test_the_severity_of_a_dead_letter_is_configurable(self) -> None:
        """FONCTIONNEMENT section 7 exige de verifier, sans fixer la sanction."""
        built = Boot(clock=FixedClock(NOW), config=BootstrapConfig(dead_letters_are_critical=False))
        await _dead_letter(built)

        report = await built.sequence.run(now=NOW)

        assert _outcome(report, StartupCheck.PENDING_EVENTS) is CheckOutcome.OK
        assert report.kill_switch_engaged is False


class TestDailyFlat:
    """ROUTINE-022 : passe l'echeance du soir, l'inventaire doit etre vide."""

    async def test_an_open_position_during_the_day_is_not_a_violation(self, boot: Boot) -> None:
        """A 11h00 Paris, deux positions ouvertes sont parfaitement saines."""
        await boot.with_open_position()

        report = await boot.sequence.run(now=NOW)

        assert _outcome(report, StartupCheck.FLAT) is CheckOutcome.OK
        assert report.trading_enabled is True

    async def test_a_position_surviving_the_flat_deadline_is_a_violation(self, boot: Boot) -> None:
        """Le flat quotidien a supprime la position heritee : elle est un incident."""
        await boot.with_open_position()
        # La fenetre « apres le flat, avant le reset » est etroite : 22h45 a
        # 23h00 Paris, soit 20h45-21h00 UTC en ete. A 23h05 Paris on serait
        # deja dans la journee suivante, dont le flat est a venir.
        after_flat = NOW.replace(hour=20, minute=50)

        report = await boot.sequence.run(now=after_flat)

        check = next(c for c in report.checks if c.check is StartupCheck.FLAT)
        assert check.outcome is CheckOutcome.INCOHERENT
        assert "FLAT_VIOLATION" in check.detail
        assert report.kill_switch_engaged is True

    async def test_an_empty_inventory_after_the_deadline_passes(self, boot: Boot) -> None:
        after_flat = NOW.replace(hour=20, minute=50)

        report = await boot.sequence.run(now=after_flat)

        assert _outcome(report, StartupCheck.FLAT) is CheckOutcome.OK

    async def test_without_a_calendar_the_check_is_skipped_and_blocks(self) -> None:
        """Sans calendrier, on ne sait pas quand le flat etait du : on ne conclut pas."""
        built = Boot(clock=FixedClock(NOW), wire_calendar=False)

        report = await built.sequence.run(now=NOW)

        assert _outcome(report, StartupCheck.FLAT) is CheckOutcome.SKIPPED
        assert report.trading_enabled is False
        assert report.kill_switch_engaged is False


class TestReportRendering:
    async def test_the_report_names_what_blocks(self) -> None:
        built = Boot(clock=None)

        rendered = render_startup_report(await built.sequence.run(now=NOW))

        assert "TRADING_DISABLED" in rendered
        assert StartupCheck.CLOCK.value in rendered

    async def test_a_clean_startup_says_so(self, boot: Boot) -> None:
        rendered = render_startup_report(await boot.sequence.run(now=NOW))

        assert "TRADING_ENABLED" in rendered
        assert "KILL_SWITCH" not in rendered

    async def test_a_halted_startup_is_explicit(self) -> None:
        built = Boot(database=HealthState.DOWN, clock=FixedClock(NOW))

        rendered = render_startup_report(await built.sequence.run(now=NOW))

        assert "ARRET" in rendered


class TestNoAutomaticRepair:
    """Le broker fait foi ; choisir quel cote a raison serait une decision metier."""

    async def test_a_discrepancy_is_never_silently_corrected(self, boot: Boot) -> None:
        broker_id = await boot.with_open_position()
        boot.execution.broker.drop_position(broker_id)
        before = len(await boot.execution.repository.list_open_positions())

        await boot.sequence.run(now=NOW)

        after = await boot.execution.repository.list_open_positions()
        assert len(after) == before

    async def test_the_module_never_writes_to_the_broker(self) -> None:
        """Garde-fou structurel : seul le Gateway ecrit (invariant 4)."""
        import inspect

        from apps.bootstrap import sequence as module

        source = inspect.getsource(module)

        assert "place_order" not in source
        assert "close_position" not in source
        assert "BrokerAdapter" not in source


def test_the_startup_report_is_immutable() -> None:
    """Un bilan de demarrage se lit ; il ne se retouche pas apres coup."""
    report = StartupReport(started_at=NOW, completed_at=NOW)

    with pytest.raises(Exception, match=r"frozen|immutable"):
        report.trading_enabled = True  # type: ignore[misc]


def test_utc_is_enforced_on_readings() -> None:
    with pytest.raises(Exception, match=r"naif|naive|UTC|utc"):
        ClockReading(source="test", at=datetime(2026, 8, 3, 9, 0))  # noqa: DTZ001


async def _dead_letter(built: Boot) -> None:
    """Amene un evenement jusqu'au `DEAD_LETTER` en epuisant ses tentatives."""
    await built.events.publish(
        EventEnvelope(
            type=EventType.ORDER_FILLED,
            severity=EventSeverity.INFO,
            pair=PAIR,
            occurred_at=NOW,
            source="test",
        )
    )
    claimed = await built.events.claim_batch(1, now=NOW)
    event_id = claimed[0].envelope.event_id
    status = EventStatus.PENDING
    while status is not EventStatus.DEAD_LETTER:
        status = await built.events.mark_failed(event_id, "panne", now=NOW)
        if status is EventStatus.PENDING:
            await built.events.claim_batch(1, now=NOW)
