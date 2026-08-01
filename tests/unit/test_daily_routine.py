"""Routine quotidienne : machine, reset de 23h00, brief et time stop (plan section 12).

Trois documents se rejoignent ici : la machine d'etat de la section 12.2, les
jalons horaires des sections 12.3 a 12.15, et le rituel de 07h00 de la
section 7. Ce qui est verifie n'est pas que la journee se deroule, mais
qu'elle **ne peut pas** se derouler autrement : aucun raccourci d'etat,
aucune anomalie de reset silencieuse, aucun brief tenu pour valide qu'Hermes
n'a pas signe.

Les deux constantes `NOW` du depot etant incompatibles, celle des fixtures
d'execution est importee sous alias explicite.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from apps.bootstrap import CheckOutcome
from apps.daily_routine import (
    NOMINAL_PATH,
    DailyRoutineOrchestrator,
    ResetCheck,
    ResetCheckReport,
    RoutineJobs,
    RoutineJobsConfig,
    advance,
    build_time_stop_policy,
    can_advance,
    expected_state_for,
    is_behind,
    path,
    rank,
    record_phase,
    review_time_stop,
    start_routine,
)
from apps.morning_brief import (
    BRIEF_BLOCKS,
    MorningBriefComposer,
    lock_watchlist,
    pairs_of,
    request_change,
    require_brief_reference,
)
from domain.enums import (
    Direction,
    DriverType,
    HealthState,
    LiquidityTier,
    NoTradeReason,
    PositionState,
    RiskLockState,
    RoutineState,
    TimeStopVerdict,
    TradingDayStatus,
    TradingPhase,
    TradingSession,
)
from domain.models import (
    MAX_WATCHLIST_SIZE,
    DailyRoutineState,
    DailyWatchlist,
    DriverOfDay,
    Pair,
    Position,
    TradingDay,
    WatchlistEntry,
)
from engines.calendar import ROUTINE_VERSION, TradingCalendarService
from engines.risk import SessionGateContext, evaluate_session_gates
from infrastructure.routine import (
    InMemoryMorningBriefRepository,
    InMemoryRoutineStateRepository,
    InMemoryTradingDayRepository,
)
from tests.fixtures.execution import NOW as EXECUTION_NOW
from tests.fixtures.execution import Harness as ExecutionHarness

D = Decimal
CALENDAR = TradingCalendarService()
PAIR = Pair("EUR_USD")

#: Lundi 3 aout 2026, heure d'ete : Paris = UTC+2.
MONDAY = date(2026, 8, 3)
SATURDAY = date(2026, 8, 8)

#: 23h00 Paris le 3 aout : le reset ouvre la journee du 4.
RESET = datetime(2026, 8, 3, 21, 0, tzinfo=UTC)
NEXT_DAY = date(2026, 8, 4)

BRIEF_AT = datetime(2026, 8, 3, 5, 30, tzinfo=UTC)  # 07h30 Paris
PREOPEN_AT = datetime(2026, 8, 3, 6, 30, tzinfo=UTC)  # 08h30 Paris
LONDON_AT = datetime(2026, 8, 3, 7, 30, tzinfo=UTC)  # 09h30 Paris
MIDDAY_AT = datetime(2026, 8, 3, 10, 0, tzinfo=UTC)  # 12h00 Paris

#: Sept paires distinctes : de quoi construire une watchlist hors bornes.
PAIRS = (
    Pair("EUR_USD"),
    Pair("GBP_USD"),
    Pair("USD_JPY"),
    Pair("AUD_USD"),
    Pair("USD_CAD"),
    Pair("EUR_GBP"),
    Pair("NZD_USD"),
)


# -- Fabriques -------------------------------------------------------------


def _trading_day(trading_date: date = MONDAY, **overrides: object) -> TradingDay:
    start, end = CALENDAR.trading_day_bounds(trading_date)
    base: dict[str, object] = {
        "source": "test",
        "trading_date": trading_date,
        "starts_at_utc": start,
        "ends_at_utc": end,
        "routine_version": ROUTINE_VERSION,
    }
    base.update(overrides)
    return TradingDay(**base)  # type: ignore[arg-type]


def _routine(*, at: datetime = RESET) -> DailyRoutineState:
    return start_routine(trading_day_id=uuid4(), trading_date=MONDAY, at=at)


def _walk_to(target: RoutineState, *, at: datetime = RESET) -> DailyRoutineState:
    """Journee amenee a `target` en suivant le parcours nominal, pas a pas."""
    state = _routine(at=at)
    for step in NOMINAL_PATH[1:]:
        if rank(state.state) >= rank(target):
            break
        state = advance(state, step, at=at)
    return state


def _entries(count: int) -> tuple[WatchlistEntry, ...]:
    """Watchlist de `count` paires, rangs 1..n (plafonnes au rang maximal)."""
    return tuple(
        WatchlistEntry(
            pair=PAIRS[index],
            rank=min(index + 1, MAX_WATCHLIST_SIZE),
            liquidity_tier="TIER_1",
            driver_alignment="aligne",
            reason="driver du jour",
        )
        for index in range(count)
    )


def _watchlist(entries: tuple[WatchlistEntry, ...], **overrides: object) -> DailyWatchlist:
    base: dict[str, object] = {
        "source": "test",
        "trading_day_id": uuid4(),
        "trading_date": MONDAY,
        "entries": entries,
    }
    base.update(overrides)
    return DailyWatchlist(**base)  # type: ignore[arg-type]


def _driver(day: TradingDay) -> DriverOfDay:
    return DriverOfDay(
        source="test",
        trading_day_id=day.id,
        trading_date=day.trading_date,
        driver_type=DriverType.INFLATION,
        summary="CPI americain au-dessus du consensus",
        valid_from=BRIEF_AT,
    )


def _position(*, opened_at: datetime | None, position_id: UUID | None = None) -> Position:
    return Position(
        id=position_id or uuid4(),
        source="test",
        pair=PAIR,
        direction=Direction.LONG,
        state=PositionState.OPEN,
        quantity=D(50000),
        opened_at=opened_at,
    )


def _outcome(report: ResetCheckReport, check: ResetCheck) -> CheckOutcome:
    found = [item for item in report.checks if item.check is check]
    assert found, f"verification {check.value} absente du reset"
    return found[0].outcome


class Feed:
    """Sonde de flux dont l'etat est pilote par le test."""

    def __init__(self, state: HealthState = HealthState.UP) -> None:
        self.state = state

    async def __call__(self) -> HealthState:
        return self.state


class Spreads:
    """Source de spread en memoire ; `None` signifie « non mesurable »."""

    def __init__(self, value: Decimal | None = D("0.00008")) -> None:
        self.value = value

    async def current_spread(self, pair: Pair) -> Decimal | None:
        return self.value


class Routine:
    """Assemble les jalons de la routine sur des dependances en memoire."""

    def __init__(self, *, probes: bool = True) -> None:
        self.execution = ExecutionHarness()
        self.days = InMemoryTradingDayRepository()
        self.states = InMemoryRoutineStateRepository()
        self.market_feed = Feed()
        self.macro_feed = Feed()
        self.spreads = Spreads()
        self.jobs = RoutineJobs(
            self.execution.risk,
            CALENDAR,
            self.days,
            config=RoutineJobsConfig(pairs=(PAIR,)),
            executions=self.execution.repository,
            broker=self.execution.broker,  # type: ignore[arg-type]
            market_feed=self.market_feed if probes else None,
            macro_feed=self.macro_feed if probes else None,
            spreads=self.spreads if probes else None,
        )
        self.orchestrator = DailyRoutineOrchestrator(CALENDAR, self.jobs, self.states)

    async def open_position(self) -> None:
        """Ouvre une vraie position par le chemin complet du Gateway."""
        request = await self.execution.approved_request()
        result = await self.execution.gateway.execute(request, now=EXECUTION_NOW)
        assert result.position_id is not None


# -- Machine d'etat --------------------------------------------------------


class TestRoutineStateMachine:
    """« La machine de la section 12.2 se parcourt un etat a la fois. »"""

    def test_the_full_nominal_sequence_reaches_completed(self) -> None:
        state = _routine()

        for step in NOMINAL_PATH[1:]:
            state = advance(state, step, at=RESET)

        assert state.state is RoutineState.COMPLETED
        assert path(state) == NOMINAL_PATH

    @pytest.mark.parametrize(
        ("current", "attempted"),
        [
            (RoutineState.CREATED, RoutineState.BRIEF_BUILDING),
            (RoutineState.RESET_CHECKS, RoutineState.WATCHLIST_LOCKED),
            (RoutineState.BRIEF_BUILDING, RoutineState.LONDON_PRIME),
            (RoutineState.WATCHLIST_LOCKED, RoutineState.MIDDAY),
            (RoutineState.ENTRY_CLOSED, RoutineState.JOURNALING),
            (RoutineState.MIDDAY, RoutineState.LONDON_PRIME),
            (RoutineState.COMPLETED, RoutineState.JOURNALING),
        ],
    )
    def test_every_shortcut_is_refused(
        self, current: RoutineState, attempted: RoutineState
    ) -> None:
        """Sauter la validation du brief, c'est sauter les garde-fous de la section 7."""
        state = _walk_to(current)

        with pytest.raises(ValueError, match="transition de routine interdite"):
            advance(state, attempted, at=RESET)

    @pytest.mark.parametrize("state", NOMINAL_PATH)
    def test_failed_is_reachable_from_every_state_of_the_path(self, state: RoutineState) -> None:
        started = _walk_to(state)

        failed = advance(started, RoutineState.FAILED, at=RESET, reason=f"panne en {state.value}")

        assert failed.state is RoutineState.FAILED
        assert failed.failure_reason == f"panne en {state.value}"

    def test_a_day_cannot_fail_without_a_recorded_reason(self) -> None:
        """Sans motif, la revue du soir n'a rien a analyser (section 16.3)."""
        state = _walk_to(RoutineState.LONDON_PRIME)

        with pytest.raises(ValueError, match="sans motif enregistre"):
            advance(state, RoutineState.FAILED, at=RESET, reason="   ")

    def test_asking_for_the_current_state_changes_nothing(self) -> None:
        """Rejouer un tick ne doit pas gonfler l'historique."""
        state = _walk_to(RoutineState.ASIA_SENTINEL)

        replayed = advance(state, RoutineState.ASIA_SENTINEL, at=RESET + timedelta(minutes=5))

        assert replayed == state
        assert path(replayed) == path(state)

    def test_the_friday_branches_are_the_only_ones(self) -> None:
        """Le vendredi, l'entry lock de 17h00 coupe l'overlap (section 12.16)."""
        assert can_advance(RoutineState.OVERLAP, RoutineState.ENTRY_CLOSED) is True
        assert can_advance(RoutineState.NY_AFTERNOON, RoutineState.ENTRY_CLOSED) is True
        assert can_advance(RoutineState.JOURNALING, RoutineState.COMPLETED) is True
        # Rien d'autre ne se saute : le flat reste sur le chemin.
        assert can_advance(RoutineState.OVERLAP, RoutineState.FLATTENING) is False
        assert can_advance(RoutineState.ENTRY_CLOSED, RoutineState.COMPLETED) is False

    def test_a_failed_day_has_no_rank_on_the_nominal_path(self) -> None:
        with pytest.raises(ValueError, match="hors du parcours nominal"):
            rank(RoutineState.FAILED)


class TestClockDrift:
    """« Comparer la phase et l'etat est le seul moyen de voir un retard. »"""

    def test_every_phase_of_the_clock_names_an_expected_state(self) -> None:
        """Une phase sans etat attendu rendrait la derive incalculable."""
        expected = {phase: expected_state_for(phase) for phase in TradingPhase}

        assert set(expected) == set(TradingPhase)
        assert RoutineState.FAILED not in set(expected.values())
        # La sequence de flat commence des la pre-reconciliation (section 14.4).
        assert expected[TradingPhase.PRE_FLAT] is RoutineState.FLATTENING
        assert expected[TradingPhase.MANDATORY_FLAT] is RoutineState.FLATTENING

    def test_a_machine_behind_the_clock_is_visible(self) -> None:
        """A 09h30, une journee encore en BRIEF_BUILDING a pris du retard."""
        state = _walk_to(RoutineState.BRIEF_BUILDING)

        assert is_behind(state, TradingPhase.LONDON_PRIME) is True
        assert is_behind(state, TradingPhase.MORNING_BRIEF) is False

    def test_a_day_ahead_of_the_clock_is_not_late(self) -> None:
        state = _walk_to(RoutineState.MIDDAY)

        assert is_behind(state, TradingPhase.LONDON_PRIME) is False

    def test_a_terminal_day_is_never_declared_late(self) -> None:
        """Signaler en derive une journee terminee noierait l'alerte utile."""
        completed = _walk_to(RoutineState.COMPLETED)
        failed = advance(_routine(), RoutineState.FAILED, at=RESET, reason="incident")

        assert is_behind(completed, TradingPhase.LONDON_PRIME) is False
        assert is_behind(failed, TradingPhase.LONDON_PRIME) is False

    def test_reading_the_clock_never_advances_the_machine(self) -> None:
        """La phase est une observation, l'etat une progression (section 12.2)."""
        state = _walk_to(RoutineState.BRIEF_BUILDING)

        observed = record_phase(state, TradingPhase.LONDON_PRIME, at=LONDON_AT)

        assert observed.state is RoutineState.BRIEF_BUILDING
        assert observed.phase is TradingPhase.LONDON_PRIME
        assert is_behind(observed, observed.phase) is True


# -- Reset de 23h00 --------------------------------------------------------


class TestResetAtElevenPm:
    """« Si une anomalie : NO_TRADE demain » (routine §23h00, ROUTINE-003)."""

    async def test_a_healthy_night_opens_the_day(self) -> None:
        routine = Routine()

        report = await routine.jobs.reset_checks(now=RESET)

        assert report.status is TradingDayStatus.OPEN
        assert report.anomalies == ()
        assert report.trading_date == NEXT_DAY
        assert report.trading_day_created is True
        assert report.kill_switch_engaged is False

    async def test_an_unreachable_broker_blocks_the_day(self) -> None:
        routine = Routine()
        routine.execution.broker.disconnect()

        report = await routine.jobs.reset_checks(now=RESET)

        assert _outcome(report, ResetCheck.BROKER) is CheckOutcome.UNAVAILABLE
        assert report.status is TradingDayStatus.NO_TRADE_DEFAULT

    async def test_a_dead_market_feed_blocks_the_day_on_its_own(self) -> None:
        routine = Routine()
        routine.market_feed.state = HealthState.DOWN

        report = await routine.jobs.reset_checks(now=RESET)

        assert _outcome(report, ResetCheck.MARKET_FEED) is CheckOutcome.UNAVAILABLE
        # Les autres sondes restent vertes : l'anomalie testee est bien isolee.
        assert _outcome(report, ResetCheck.BROKER) is CheckOutcome.OK
        assert _outcome(report, ResetCheck.MACRO_FEED) is CheckOutcome.OK
        assert report.status is TradingDayStatus.NO_TRADE_DEFAULT

    async def test_a_dead_macro_feed_blocks_the_day_on_its_own(self) -> None:
        routine = Routine()
        routine.macro_feed.state = HealthState.DOWN

        report = await routine.jobs.reset_checks(now=RESET)

        assert _outcome(report, ResetCheck.MACRO_FEED) is CheckOutcome.UNAVAILABLE
        assert _outcome(report, ResetCheck.MARKET_FEED) is CheckOutcome.OK
        assert report.status is TradingDayStatus.NO_TRADE_DEFAULT

    async def test_an_inherited_kill_switch_blocks_the_day(self) -> None:
        """RISK-021 : le verrou est constate au reset, jamais leve tout seul."""
        routine = Routine()
        await routine.execution.risk.set_kill_switch(
            engaged=True, reason="incident de la veille", now=EXECUTION_NOW
        )

        report = await routine.jobs.reset_checks(now=RESET)

        assert _outcome(report, ResetCheck.KILL_SWITCH) is CheckOutcome.UNAVAILABLE
        assert report.status is TradingDayStatus.NO_TRADE_DEFAULT
        assert report.kill_switch_engaged is True

    async def test_a_position_surviving_the_night_is_a_flat_violation(self) -> None:
        """ROUTINE-022 : a 23h00, `open_positions` doit valoir zero."""
        routine = Routine()
        await routine.open_position()

        report = await routine.jobs.reset_checks(now=RESET)

        flat = next(item for item in report.checks if item.check is ResetCheck.FLAT)
        assert flat.outcome is CheckOutcome.INCOHERENT
        assert "FLAT_VIOLATION" in flat.detail
        assert report.status is TradingDayStatus.NO_TRADE_DEFAULT
        state = await routine.execution.risk.current_state(now=RESET)
        assert state.lock_state is RiskLockState.KILL_SWITCH

    async def test_a_missing_probe_is_not_good_news(self) -> None:
        """Une sonde absente donne SKIPPED, et SKIPPED bloque aussi."""
        routine = Routine(probes=False)

        report = await routine.jobs.reset_checks(now=RESET)

        assert _outcome(report, ResetCheck.MARKET_FEED) is CheckOutcome.SKIPPED
        assert _outcome(report, ResetCheck.MACRO_FEED) is CheckOutcome.SKIPPED
        assert _outcome(report, ResetCheck.SPREAD) is CheckOutcome.SKIPPED
        assert report.status is TradingDayStatus.NO_TRADE_DEFAULT

    async def test_an_unmeasurable_spread_blocks_the_day(self) -> None:
        """Le reset verifie la mesurabilite, pas l'etroitesse (rollover de 23h00)."""
        routine = Routine()
        routine.spreads.value = None

        report = await routine.jobs.reset_checks(now=RESET)

        assert _outcome(report, ResetCheck.SPREAD) is CheckOutcome.UNAVAILABLE
        assert report.status is TradingDayStatus.NO_TRADE_DEFAULT

    async def test_a_late_reset_cannot_vouch_for_the_night(self) -> None:
        """Redemarrage du VPS trois heures apres : la nuit n'a pas ete verifiee."""
        routine = Routine()

        report = await routine.jobs.reset_checks(now=RESET + timedelta(hours=3))

        assert _outcome(report, ResetCheck.SCHEDULE) is CheckOutcome.UNAVAILABLE
        assert report.status is TradingDayStatus.NO_TRADE_DEFAULT

    async def test_a_blocked_day_never_becomes_tradable_again(self) -> None:
        """Un second reset qui ne voit plus l'anomalie ne l'efface pas."""
        routine = Routine()
        routine.market_feed.state = HealthState.DOWN
        await routine.jobs.reset_checks(now=RESET)
        routine.market_feed.state = HealthState.UP

        report = await routine.jobs.reset_checks(now=RESET)

        assert report.status is TradingDayStatus.NO_TRADE_DEFAULT
        assert report.trading_day_created is False


class TestOrchestratedDay:
    """« Le service orchestre le temps. Hermes reste le decideur » (section 12.1)."""

    async def test_the_tick_stops_on_the_barrier_hermes_owns(self) -> None:
        routine = Routine()

        report = await routine.orchestrator.tick(now=LONDON_AT)

        assert report.state_after is RoutineState.BRIEF_BUILDING
        assert report.blocked_on is RoutineState.BRIEF_VALIDATED
        assert report.behind is True

    async def test_a_missed_milestone_is_not_replayed_after_the_fact(self) -> None:
        """Rejouer a 09h30 la sentinelle de 01h00 fabriquerait une surveillance."""
        routine = Routine()

        report = await routine.orchestrator.tick(now=LONDON_AT)

        assert RoutineState.ASIA_SENTINEL in report.catch_up
        assert "asia_sentinel" not in report.jobs_run
        assert report.jobs_run == ("reset_checks",)

    async def test_a_non_trading_day_opens_no_routine(self) -> None:
        """Creer une journee vide le samedi fausserait les statistiques."""
        routine = Routine()

        report = await routine.orchestrator.tick(now=CALENDAR.at_local(SATURDAY, MIDDAY_AT.time()))

        assert report.skipped_reason == "NON_TRADING_DAY"
        assert report.state_after is None

    async def test_only_hermes_barriers_can_be_confirmed(self) -> None:
        """Ouvrir `confirm` a tous les etats ferait de la machine une decoration."""
        routine = Routine()

        with pytest.raises(ValueError, match="barriere d'Hermes"):
            await routine.orchestrator.confirm(RoutineState.LONDON_PRIME, at=LONDON_AT)


# -- Morning Brief ---------------------------------------------------------


class TestMorningBrief:
    """« C'est le moment le plus important de la journee » (routine §07h00)."""

    def test_the_brief_belongs_to_the_seven_to_eight_window(self) -> None:
        opens = CALENDAR.at_local(MONDAY, CALENDAR.config.morning_brief.start)
        closes = CALENDAR.at_local(MONDAY, CALENDAR.config.morning_brief.end)

        brief = MorningBriefComposer(CALENDAR).compose(trading_day=_trading_day(), at=BRIEF_AT)

        assert opens <= brief.generated_at < closes
        assert CALENDAR.current_phase(brief.generated_at) is TradingPhase.MORNING_BRIEF
        assert expected_state_for(TradingPhase.MORNING_BRIEF) is RoutineState.BRIEF_BUILDING
        # A 08h00 la fenetre est close : le pre-open a commence.
        assert CALENDAR.current_phase(closes) is TradingPhase.LONDON_PREOPEN

    async def test_a_trading_day_carries_exactly_one_brief(self) -> None:
        day = _trading_day()
        composer = MorningBriefComposer(CALENDAR)
        briefs = InMemoryMorningBriefRepository()
        await briefs.save_brief(composer.compose(trading_day=day, at=BRIEF_AT))
        second = composer.compose(trading_day=day, at=BRIEF_AT + timedelta(minutes=15))

        await briefs.save_brief(second)

        stored = await briefs.get_brief(day.id)
        assert stored is not None
        assert stored.id == second.id
        assert await briefs.get_brief_for_date(day.trading_date) == stored

    def test_the_composer_never_signs_the_brief_itself(self) -> None:
        """Section 7.4 : le composeur assemble, Hermes decide."""
        day = _trading_day()

        brief = MorningBriefComposer(CALENDAR).compose(
            trading_day=day,
            at=BRIEF_AT,
            proposed_driver=_driver(day),
            watchlist=_watchlist(_entries(4), trading_day_id=day.id),
        )

        assert brief.is_validated is False
        assert brief.validated_by_hermes_at is None
        assert brief.is_complete is False

    def test_a_brief_is_complete_only_once_hermes_has_validated_it(self) -> None:
        day = _trading_day()
        brief = MorningBriefComposer(CALENDAR).compose(
            trading_day=day,
            at=BRIEF_AT,
            proposed_driver=_driver(day),
            watchlist=_watchlist(_entries(3), trading_day_id=day.id),
        )

        validated = brief.model_copy(update={"validated_by_hermes_at": BRIEF_AT})

        assert validated.is_validated is True
        assert validated.is_complete is True

    def test_a_validated_brief_without_a_driver_is_still_incomplete(self) -> None:
        """`is_complete` exige driver + watchlist + validation, les trois."""
        day = _trading_day()
        composer = MorningBriefComposer(CALENDAR)
        without_driver = composer.compose(
            trading_day=day, at=BRIEF_AT, watchlist=_watchlist(_entries(3), trading_day_id=day.id)
        ).model_copy(update={"validated_by_hermes_at": BRIEF_AT})
        without_watchlist = composer.compose(
            trading_day=day, at=BRIEF_AT, proposed_driver=_driver(day)
        ).model_copy(update={"validated_by_hermes_at": BRIEF_AT})

        assert without_driver.is_complete is False
        assert without_watchlist.is_complete is False

    def test_a_missing_source_is_named_and_never_replaced(self) -> None:
        """Section 5.6 : le brief reste utilisable, a condition de le savoir."""
        day = _trading_day()

        brief = MorningBriefComposer(CALENDAR).compose(
            trading_day=day,
            at=BRIEF_AT,
            proposed_driver=_driver(day),
            watchlist=_watchlist(_entries(3), trading_day_id=day.id),
        )

        assert "rates_repricing" in brief.degraded_sources
        assert "currency_scores" in brief.degraded_sources
        assert brief.rates_repricing == {}
        assert brief.currency_scores == {}
        # Ce qui a ete fourni n'est pas signale comme degrade.
        assert "driver_of_day" not in brief.degraded_sources
        assert "watchlist" not in brief.degraded_sources

    def test_an_empty_brief_names_all_ten_blocks(self) -> None:
        composer = MorningBriefComposer(CALENDAR)

        brief = composer.compose(trading_day=_trading_day(), at=BRIEF_AT)

        assert composer.missing_blocks(brief) == BRIEF_BLOCKS
        assert set(brief.degraded_sources) == set(BRIEF_BLOCKS)


# -- Watchlist -------------------------------------------------------------


class TestWatchlist:
    """« Un grand trader en choisit 4 le matin » (plan section 4.6, ROUTINE-005)."""

    @pytest.mark.parametrize("count", [3, 4, 5, 6])
    def test_three_to_six_pairs_are_accepted(self, count: int) -> None:
        watchlist = _watchlist(_entries(count))

        assert len(watchlist.entries) == count
        assert pairs_of(watchlist) == PAIRS[:count]

    def test_two_pairs_are_refused_at_construction(self) -> None:
        entries = _entries(2)

        with pytest.raises(ValidationError, match="attendu entre 3 et 6"):
            _watchlist(entries)

    def test_seven_pairs_are_refused_at_construction(self) -> None:
        entries = _entries(7)

        with pytest.raises(ValidationError, match="7 paires, attendu entre 3 et 6"):
            _watchlist(entries)

    def test_no_pair_may_appear_twice(self) -> None:
        entries = (*_entries(2), _entries(1)[0].model_copy(update={"rank": 3}))

        with pytest.raises(ValidationError, match="figure deux fois"):
            _watchlist(entries)

    def test_ranks_must_run_from_one_without_a_hole(self) -> None:
        entries = (*_entries(2), _entries(3)[2].model_copy(update={"rank": 4}))

        with pytest.raises(ValidationError, match=r"rangs doivent etre 1\.\.n"):
            _watchlist(entries)

    def test_locking_is_idempotent(self) -> None:
        """Repousser `locked_at` effacerait l'heure ou la journee a ete arretee."""
        locked = lock_watchlist(_watchlist(_entries(4)), at=BRIEF_AT)

        relocked = lock_watchlist(locked, at=LONDON_AT)

        assert locked.is_locked is True
        assert locked.locked_at == BRIEF_AT
        assert relocked.locked_at == BRIEF_AT

    def test_a_change_after_the_lock_needs_a_justification(self) -> None:
        """ROUTINE-006 : la contrainte est « ne pas pouvoir changer sans dire pourquoi »."""
        locked = lock_watchlist(_watchlist(_entries(4)), at=BRIEF_AT)

        with pytest.raises(ValueError, match="ROUTINE-006"):
            request_change(locked, reason="  ", at=MIDDAY_AT)

    def test_a_justified_change_is_recorded_with_its_reason(self) -> None:
        locked = lock_watchlist(_watchlist(_entries(4)), at=BRIEF_AT)

        changed = request_change(
            locked, reason="BCE surprise : le driver du jour change", at=MIDDAY_AT
        )

        assert changed.change_reason == "BCE surprise : le driver du jour change"
        assert changed.changed_at == MIDDAY_AT
        assert changed.is_locked is True
        assert changed.version == locked.version + 1

    def test_a_change_recorded_without_a_reason_is_refused_by_the_contract(self) -> None:
        """Le contrat ferme aussi la porte, pas seulement la fonction."""
        with pytest.raises(ValidationError, match="sans justification"):
            _watchlist(_entries(4), changed_at=MIDDAY_AT)

    def test_a_change_still_obeys_the_size_bounds(self) -> None:
        """Une modification justifiee n'est pas une derogation aux bornes."""
        locked = lock_watchlist(_watchlist(_entries(4)), at=BRIEF_AT)

        with pytest.raises(ValidationError, match="attendu entre 3 et 6"):
            request_change(locked, reason="evenement majeur", at=MIDDAY_AT, entries=_entries(7))


# -- Dependance au brief ---------------------------------------------------


class TestBriefDependency:
    """« Toute entree posterieure a 08h00 cite ses trois references » (ROUTINE-007)."""

    def test_an_entry_after_eight_without_the_three_references_is_refused(self) -> None:
        reason = require_brief_reference(
            at=LONDON_AT,
            phase=TradingPhase.LONDON_PRIME,
            brief_id=None,
            watchlist_entry_id=None,
            conditional_plan_id=None,
            calendar=CALENDAR,
        )

        assert reason is NoTradeReason.NOT_IN_WATCHLIST

    def test_the_three_references_together_open_the_door(self) -> None:
        reason = require_brief_reference(
            at=LONDON_AT,
            phase=TradingPhase.LONDON_PRIME,
            brief_id=uuid4(),
            watchlist_entry_id=uuid4(),
            conditional_plan_id=uuid4(),
            calendar=CALENDAR,
        )

        assert reason is None

    def test_two_references_out_of_three_are_not_enough(self) -> None:
        reason = require_brief_reference(
            at=LONDON_AT,
            phase=TradingPhase.LONDON_PRIME,
            brief_id=uuid4(),
            watchlist_entry_id=uuid4(),
            conditional_plan_id=None,
            calendar=CALENDAR,
        )

        assert reason is NoTradeReason.NOT_IN_WATCHLIST

    def test_a_critical_asian_event_before_the_brief_is_the_only_exception(self) -> None:
        """Le brief n'existe pas encore a 03h00 : il ne peut pas etre cite."""
        night = datetime(2026, 8, 3, 1, 0, tzinfo=UTC)  # 03h00 Paris

        reason = require_brief_reference(
            at=night,
            phase=TradingPhase.ASIA_SENTINEL,
            brief_id=None,
            watchlist_entry_id=None,
            conditional_plan_id=None,
            calendar=CALENDAR,
            critical_asian_event=True,
        )

        assert reason is None

    def test_a_night_entry_without_a_critical_event_is_out_of_discipline(self) -> None:
        night = datetime(2026, 8, 3, 1, 0, tzinfo=UTC)

        reason = require_brief_reference(
            at=night,
            phase=TradingPhase.ASIA_SENTINEL,
            brief_id=None,
            watchlist_entry_id=None,
            conditional_plan_id=None,
            calendar=CALENDAR,
        )

        assert reason is NoTradeReason.NOT_IN_WATCHLIST

    def test_the_asian_exception_expires_with_the_brief_window(self) -> None:
        """A 09h30 l'evenement asiatique ne dispense plus de citer le brief."""
        reason = require_brief_reference(
            at=LONDON_AT,
            phase=TradingPhase.LONDON_PRIME,
            brief_id=None,
            watchlist_entry_id=None,
            conditional_plan_id=None,
            calendar=CALENDAR,
            critical_asian_event=True,
        )

        assert reason is NoTradeReason.NOT_IN_WATCHLIST

    def test_the_boundary_is_the_end_of_the_brief_window(self) -> None:
        """La frontiere est l'instant du calendrier, pas une constante recopiee."""
        closes = CALENDAR.at_local(MONDAY, CALENDAR.config.morning_brief.end)

        just_before = require_brief_reference(
            at=closes - timedelta(seconds=1),
            phase=TradingPhase.MORNING_BRIEF,
            brief_id=None,
            watchlist_entry_id=None,
            conditional_plan_id=None,
            calendar=CALENDAR,
            critical_asian_event=True,
        )
        exactly_at = require_brief_reference(
            at=closes,
            phase=TradingPhase.LONDON_PREOPEN,
            brief_id=None,
            watchlist_entry_id=None,
            conditional_plan_id=None,
            calendar=CALENDAR,
            critical_asian_event=True,
        )

        assert just_before is None
        assert exactly_at is NoTradeReason.NOT_IN_WATCHLIST


# -- Pre-open et midi ------------------------------------------------------


class TestLondonPreOpen:
    """« AUCUNE ENTREE » entre 08h00 et 09h00 (section 12.6, ROUTINE-008)."""

    def test_the_pre_open_phase_allows_no_entry_at_all(self) -> None:
        assert CALENDAR.current_phase(PREOPEN_AT) is TradingPhase.LONDON_PREOPEN
        assert TradingPhase.LONDON_PREOPEN.allows_new_entries is False

    def test_the_calendar_refuses_the_hour_itself(self) -> None:
        """Le premier mouvement de l'open est un piege : la fenetre est fermee."""
        verdict = CALENDAR.evaluate_entry_time(PAIR, PREOPEN_AT)

        assert verdict.allowed is False
        assert NoTradeReason.WINDOW_CLOSED in verdict.reasons

    def test_the_risk_engine_refuses_the_hour_a_second_time(self) -> None:
        """Double lecture volontaire : le Risk Engine ne fait pas confiance au verdict."""
        gate = CALENDAR.evaluate_entry_time(PAIR, PREOPEN_AT)
        context = SessionGateContext(
            gate=gate,
            liquidity_tier=LiquidityTier.TIER_1,
            morning_brief_id=uuid4(),
            watchlist_entry_id=uuid4(),
            conditional_plan_id=uuid4(),
        )

        assert NoTradeReason.WINDOW_CLOSED in evaluate_session_gates(context)

    async def test_the_pre_open_job_authorises_nothing(self) -> None:
        routine = Routine()

        report = await routine.jobs.london_preopen(now=PREOPEN_AT)

        assert report.entries_allowed is False
        assert report.trading_date == MONDAY


class TestMidday:
    """« Par defaut : NO_NEW_ENTRY. Exception : setup A+ » (section 12.8)."""

    def test_midday_is_never_a_prime_window(self) -> None:
        """Les deux fenetres prime sont Londres et l'overlap, pas le midi."""
        assert TradingPhase.MIDDAY.is_prime is False
        assert TradingPhase.LONDON_PRIME.is_prime is True
        assert TradingPhase.LONDON_NY_OVERLAP.is_prime is True

    def test_the_midday_phase_is_reached_at_eleven_thirty(self) -> None:
        assert CALENDAR.current_phase(MIDDAY_AT) is TradingPhase.MIDDAY

    def test_an_ordinary_midday_setup_is_refused_by_default(self) -> None:
        """Sans marqueur A+ deterministe, midi doit refuser, pas laisser passer."""
        gate = CALENDAR.evaluate_entry_time(PAIR, MIDDAY_AT)
        context = SessionGateContext(
            gate=gate,
            liquidity_tier=LiquidityTier.TIER_1,
            morning_brief_id=uuid4(),
            watchlist_entry_id=uuid4(),
            conditional_plan_id=uuid4(),
        )

        assert evaluate_session_gates(context) != ()


# -- Time stop -------------------------------------------------------------


class TestTimeStop:
    """« Un trade qui n'a pas marche dans sa fenetre n'a plus de raison d'exister. »"""

    def test_the_deadline_is_the_minimum_of_the_three_bounds(self) -> None:
        """ROUTINE-020 : min(ouverture + duree max, fin de session, flat)."""
        opened_at = datetime(2026, 8, 3, 9, 0, tzinfo=UTC)  # 11h00 Paris, Londres

        policy = build_time_stop_policy(_position(opened_at=opened_at), calendar=CALENDAR)

        assert policy is not None
        assert policy.setup_session is TradingSession.LONDON
        assert policy.max_holding_deadline == opened_at + timedelta(
            hours=CALENDAR.config.max_holding_hours
        )
        assert policy.session_end_at == CALENDAR.session_end(opened_at)
        assert policy.mandatory_flat_deadline == CALENDAR.flat_deadline(MONDAY)
        assert policy.effective_deadline == min(
            policy.max_holding_deadline, policy.session_end_at, policy.mandatory_flat_deadline
        )

    def test_the_session_is_read_on_the_opening_not_on_the_review(self) -> None:
        """Un trade ouvert a 10h00 appartient a Londres, meme relu a 21h30."""
        opened_at = datetime(2026, 8, 3, 8, 0, tzinfo=UTC)  # 10h00 Paris

        policy = build_time_stop_policy(_position(opened_at=opened_at), calendar=CALENDAR)

        assert policy is not None
        assert policy.setup_session is TradingSession.LONDON
        assert policy.setup_session is not CALENDAR.current_session(
            datetime(2026, 8, 3, 19, 30, tzinfo=UTC)
        )

    def test_a_position_without_an_opening_instant_has_no_policy(self) -> None:
        """Fabriquer une echeance depuis l'heure courante daterait le trade de maintenant."""
        assert build_time_stop_policy(_position(opened_at=None), calendar=CALENDAR) is None

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(minutes=st.integers(min_value=0, max_value=23 * 60 - 1))
    def test_the_effective_deadline_never_passes_the_flat(self, minutes: int) -> None:
        """ROUTINE-021 : aucune prolongation au-dela du flat, a aucune heure."""
        start, _end = CALENDAR.trading_day_bounds(MONDAY)
        opened_at = start + timedelta(minutes=minutes)

        policy = build_time_stop_policy(_position(opened_at=opened_at), calendar=CALENDAR)

        assert policy is not None
        assert policy.effective_deadline <= policy.mandatory_flat_deadline

    def test_an_unconfirmed_thesis_closes_the_position(self) -> None:
        """Une these non confirmee n'est pas une these confirmee (section 14.2)."""
        policy = build_time_stop_policy(
            _position(opened_at=datetime(2026, 8, 3, 9, 0, tzinfo=UTC)), calendar=CALENDAR
        )
        assert policy is not None

        assert review_time_stop(policy, at=policy.effective_deadline) is TimeStopVerdict.CLOSE
        assert (
            review_time_stop(policy, at=policy.effective_deadline, still_valid=False)
            is TimeStopVerdict.CLOSE
        )

    def test_a_confirmed_thesis_keeps_the_position_until_the_flat(self) -> None:
        policy = build_time_stop_policy(
            _position(opened_at=datetime(2026, 8, 3, 9, 0, tzinfo=UTC)), calendar=CALENDAR
        )
        assert policy is not None

        verdict = review_time_stop(policy, at=policy.effective_deadline, still_valid=True)

        assert verdict is TimeStopVerdict.KEEP

    def test_before_the_deadline_nothing_is_decided(self) -> None:
        policy = build_time_stop_policy(
            _position(opened_at=datetime(2026, 8, 3, 9, 0, tzinfo=UTC)), calendar=CALENDAR
        )
        assert policy is not None

        verdict = review_time_stop(policy, at=policy.effective_deadline - timedelta(minutes=1))

        assert verdict is TimeStopVerdict.KEEP

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(offset_minutes=st.integers(min_value=-240, max_value=240))
    def test_no_conviction_survives_the_mandatory_flat(self, offset_minutes: int) -> None:
        policy = build_time_stop_policy(
            _position(opened_at=datetime(2026, 8, 3, 9, 0, tzinfo=UTC)), calendar=CALENDAR
        )
        assert policy is not None
        at = policy.mandatory_flat_deadline + timedelta(minutes=offset_minutes)

        verdict = review_time_stop(policy, at=at, still_valid=True)

        expected = (
            TimeStopVerdict.FORCED_BY_FLAT
            if at >= policy.mandatory_flat_deadline
            else TimeStopVerdict.KEEP
        )
        assert verdict is expected

    async def test_the_review_never_writes_to_the_broker(self) -> None:
        """Le jalon rend des verdicts ; le pipeline habituel les applique."""
        routine = Routine()
        await routine.open_position()

        report = await routine.jobs.time_stop_review(now=datetime(2026, 8, 3, 19, 30, tzinfo=UTC))

        assert len(report.reviewed) == 1
        assert report.to_close == report.reviewed
        assert len(await routine.execution.broker.get_positions()) == 1


# -- Garde-fous globaux ----------------------------------------------------


def test_the_routine_machine_covers_every_state_of_the_vocabulary() -> None:
    """Un etat sans transition serait une journee qui ne peut ni avancer ni echouer."""
    covered = {*NOMINAL_PATH, RoutineState.FAILED}

    assert covered == set(RoutineState)


def test_the_state_machine_never_reads_the_wall_clock() -> None:
    """Section 12.2 : rejouer une journee doit rendre exactement le meme parcours.

    Le controle porte sur les appels reels, pas sur le texte : la docstring du
    module cite `utc_now()` pour dire qu'il ne l'appelle jamais.
    """
    import ast
    import inspect

    from apps.daily_routine import state_machine as module

    tree = ast.parse(inspect.getsource(module))
    called = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }

    assert "utc_now" not in called
    assert "now" not in called
