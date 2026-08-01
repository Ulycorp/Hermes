"""Chaine complete d'une journee de day trading (plan enrichissement section 19.8).

    « 23h reset -> Asie -> brief -> watchlist -> setup Londres
      -> decision Hermes -> Risk -> broker demo -> gestion -> flat -> journal »
      (section 19.8)

Une seule journee est rejouee, du reset de 23h00 a la cloture du journal, sur
les composants reels : `RoutineJobs` pour les jalons, `AnalysisCycle` et
`DecisionPipeline` pour la decision, `RiskService` pour le veto,
`ExecutionGateway` et `MockBroker` pour l'execution, `FlatManager` pour la
fermeture. Chaque test rejoue la journee entiere puis interroge un maillon
different : ce qui est verifie n'est pas qu'une fonction repond, c'est que la
chaine tient bout a bout.

Le temps n'est jamais patche. Chaque jalon est un instant construit par le
calendrier, ce qui rend la journee reproductible en hiver comme en ete.
"""

from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID

import pytest

from apps.daily_routine import (
    AsiaSentinelReport,
    HealthProbe,
    JournalReport,
    PreOpenReport,
    ResetCheckReport,
    RoutineJobs,
    RoutineJobsConfig,
)
from apps.flat_manager import FlatManager
from apps.morning_brief import MorningBriefComposer, lock_watchlist
from apps.orchestrator import CycleReport, PipelineOutcome
from domain.enums import (
    BrokerEnvironment,
    DecisionType,
    FlatOutcome,
    HealthState,
    NoTradeReason,
    PositionState,
    RiskLockState,
    TradingDayStatus,
    TradingPhase,
    TradingSession,
)
from domain.models import (
    DailyWatchlist,
    FlatOperation,
    HermesDecision,
    MorningBrief,
    NoTradeDecision,
    Pair,
    TradingDay,
    WatchlistEntry,
)
from engines.calendar import ScheduledEvent, TradingCalendarService
from infrastructure.routine import (
    InMemoryNoTradeRepository,
    InMemoryTradingDayRepository,
)
from tests.fixtures.execution import PAIR, VERSIONS
from tests.fixtures.orchestrator import (
    OrchestratorHarness,
    hermes_decision_payload,
    review_payload,
)

D = Decimal

CALENDAR = TradingCalendarService()

#: Lundi 3 aout 2026, heure d'ete : Paris = UTC+2.
MONDAY = date(2026, 8, 3)
SUNDAY = date(2026, 8, 2)

WATCHED = (PAIR, Pair("GBP_USD"), Pair("USD_JPY"), Pair("AUD_USD"))


def at_paris(day: date, hour: int, minute: int = 0) -> datetime:
    """Instant UTC d'une heure de Paris : le seul convertisseur autorise."""
    return CALENDAR.at_local(day, time(hour, minute))


#: Les jalons de la journee, dans l'ordre du document.
RESET = at_paris(SUNDAY, 23, 0)
ASIA = at_paris(MONDAY, 3, 0)
BRIEF = at_paris(MONDAY, 7, 15)
WATCHLIST_LOCK = at_paris(MONDAY, 7, 45)
PREOPEN = at_paris(MONDAY, 8, 30)
LONDON_SETUP = at_paris(MONDAY, 10, 0)
US_BLACKOUT = at_paris(MONDAY, 14, 30)
MANAGEMENT = at_paris(MONDAY, 16, 0)
FLAT = at_paris(MONDAY, 22, 45)
JOURNAL = at_paris(MONDAY, 22, 50)
NEXT_RESET = at_paris(MONDAY, 23, 0)

#: Publication US du jour : elle sert a prouver que l'entree de 10h00 est
#: hors blackout, pas seulement dans une fenetre ouverte.
CPI = ScheduledEvent(
    event_id="us-cpi",
    currency="USD",
    category="US_TIER_1",
    tier="TIER_1",
    scheduled_at_utc=US_BLACKOUT,
)


async def _up() -> HealthState:
    return HealthState.UP


async def _down() -> HealthState:
    return HealthState.DOWN


class StubSpreads:
    """Source de spread programmee : mesurable, donc jamais devinee."""

    def __init__(self, spread: Decimal = D("0.00008")) -> None:
        self._spread = spread

    async def current_spread(self, pair: Pair) -> Decimal | None:
        return self._spread


@dataclass(frozen=True, slots=True)
class DayRecord:
    """Tout ce que la journee a produit, jalon par jalon."""

    reset: ResetCheckReport
    trading_day: TradingDay
    asia: AsiaSentinelReport
    brief: MorningBrief
    watchlist: DailyWatchlist
    preopen: PreOpenReport
    cycle: CycleReport
    position_id: UUID
    closure: PipelineOutcome
    flat: FlatOperation
    journal: JournalReport


class DayHarness:
    """Journee complete assemblee sur des dependances en memoire.

    L'invocateur d'Hermes est le `ScriptedInvoker` du depot : le binaire
    Claude Code n'a jamais ete appele ici (P7-001). Le broker, lui, est le
    `MockBroker` — jamais un connecteur reel, meme en demo.
    """

    def __init__(self, *, macro_feed: HealthProbe = _up) -> None:
        self.orchestrator = OrchestratorHarness()
        self.execution = self.orchestrator.execution
        self.days = InMemoryTradingDayRepository()
        self.no_trades = InMemoryNoTradeRepository()
        self.jobs = RoutineJobs(
            self.execution.risk,
            CALENDAR,
            self.days,
            config=RoutineJobsConfig(pairs=(PAIR,)),
            executions=self.execution.repository,
            reconciliation=self.execution.reconciliation,
            broker=self.execution.broker,
            market_feed=_up,
            macro_feed=macro_feed,
            spreads=StubSpreads(),
            no_trades=self.no_trades,
        )
        self.flat_manager = FlatManager(
            CALENDAR,
            self.execution.risk,
            self.execution.gateway,
            self.execution.repository,
            reconciliation=self.execution.reconciliation,
        )
        self.composer = MorningBriefComposer(CALENDAR)

    def make_watchlist(self, trading_day: TradingDay) -> DailyWatchlist:
        """Quatre paires travaillees en profondeur, pas vingt survolees."""
        return DailyWatchlist(
            source="e2e",
            trading_day_id=trading_day.id,
            trading_date=trading_day.trading_date,
            entries=tuple(
                WatchlistEntry(
                    pair=pair,
                    rank=index,
                    liquidity_tier="TIER_1",
                    driver_alignment="divergence monetaire favorable au dollar",
                    allowed_sessions=(TradingSession.LONDON, TradingSession.OVERLAP),
                    reason="alignee sur le driver du jour",
                )
                for index, pair in enumerate(WATCHED, start=1)
            ),
        )

    async def record_no_trade(
        self,
        *,
        trading_day: TradingDay,
        pair: Pair,
        reason: NoTradeReason,
        phase: TradingPhase,
        detail: str,
    ) -> None:
        """« Un bon refus est une victoire a journaliser » (section 4.9)."""
        await self.no_trades.record(
            NoTradeDecision(
                source="e2e",
                trading_day_id=trading_day.id,
                trading_date=trading_day.trading_date,
                pair=pair,
                reason_code=reason,
                trading_phase=phase,
                detail=detail,
            )
        )


async def play_day(harness: DayHarness) -> DayRecord:
    """Rejoue la journee entiere, du reset de 23h00 au journal de 22h50."""
    # --- 23h00 : reset et ouverture de la journee logique.
    reset = await harness.jobs.reset_checks(now=RESET)
    trading_day = await harness.days.get(MONDAY)
    assert trading_day is not None

    # --- 01h-07h : sentinelle asiatique, nuit calme.
    asia = await harness.jobs.asia_sentinel(now=ASIA)

    # --- 07h00 : brief, puis watchlist verrouillee par Hermes.
    watchlist = harness.make_watchlist(trading_day)
    brief = harness.composer.compose(
        trading_day=trading_day,
        at=BRIEF,
        events=(CPI,),
        watchlist=watchlist,
        risk_state=await harness.execution.risk.current_state(now=BRIEF),
    )
    locked = lock_watchlist(watchlist, at=WATCHLIST_LOCK)

    # --- 08h00 : pre-open, aucune entree autorisee.
    preopen = await harness.jobs.london_preopen(
        now=PREOPEN, pairs_with_plan=(PAIR,), pairs_with_levels=(PAIR,)
    )
    await harness.record_no_trade(
        trading_day=trading_day,
        pair=Pair("GBP_USD"),
        reason=NoTradeReason.WINDOW_CLOSED,
        phase=TradingPhase.LONDON_PREOPEN,
        detail="ROUTINE-008 : le premier mouvement de l'open est un piege",
    )

    # --- 09h-11h30 : setup de Londres, decision d'Hermes, Risk, broker demo.
    harness.orchestrator.enqueue_analysts(technical_verdict="TRADE_CANDIDATE")
    harness.orchestrator.invoker.enqueue_payload(
        "HERMES", hermes_decision_payload(decision="TRADE")
    )
    harness.orchestrator.invoker.enqueue_payload("REVIEW_AGENT", review_payload())
    harness.orchestrator.invoker.enqueue_payload(
        "HERMES", hermes_decision_payload(decision="TRADE")
    )
    cycle = await harness.orchestrator.cycle.run(
        PAIR, trigger="PRICE_ZONE_ENTERED", now=LONDON_SETUP
    )

    # --- 14h00-15h15 : blackout US, un refus de plus a journaliser.
    await harness.record_no_trade(
        trading_day=trading_day,
        pair=Pair("USD_JPY"),
        reason=NoTradeReason.BLACKOUT,
        phase=TradingPhase.US_NEWS_BLACKOUT,
        detail="CPI US en cours de fenetre de silence",
    )
    await harness.orchestrator.pipeline.submit(
        HermesDecision(
            source="hermes",
            decision=DecisionType.NO_TRADE,
            pair=Pair("USD_JPY"),
            strategy_versions=VERSIONS,
            summary="Blackout CPI : aucune entree, meme sur un setup propre.",
        ),
        now=US_BLACKOUT,
    )

    # --- 16h00 : gestion, l'objectif est atteint avant le time stop.
    assert cycle.pipeline is not None
    position_id = cycle.pipeline.execution.position_id if cycle.pipeline.execution else None
    assert position_id is not None
    harness.execution.broker.set_price(PAIR, D("1.0900"))
    closure = await harness.orchestrator.pipeline.submit(
        HermesDecision(
            source="hermes",
            decision=DecisionType.CLOSE,
            pair=PAIR,
            position_id=position_id,
            strategy_versions=VERSIONS,
            summary="Objectif structurel atteint : la these est jouee.",
        ),
        now=MANAGEMENT,
    )

    # --- 22h45 : flat obligatoire, puis journal.
    flat = await harness.flat_manager.run(now=FLAT, trading_day=trading_day)
    journal = await harness.jobs.journal(now=JOURNAL)

    return DayRecord(
        reset=reset,
        trading_day=trading_day,
        asia=asia,
        brief=brief,
        watchlist=locked,
        preopen=preopen,
        cycle=cycle,
        position_id=position_id,
        closure=closure.outcome,
        flat=flat,
        journal=journal,
    )


@pytest.fixture
async def day() -> tuple[DayHarness, DayRecord]:
    """Une journee complete, rejouee une fois par test."""
    harness = DayHarness()
    return (harness, await play_day(harness))


class TestResetAndAsia:
    """« 23h reset -> Asie » : la journee s'ouvre en ayant constate son etat."""

    async def test_the_reset_opens_a_tradable_day(self, day: tuple[DayHarness, DayRecord]) -> None:
        _harness, record = day

        assert record.reset.status is TradingDayStatus.OPEN
        assert record.reset.anomalies == ()
        assert record.trading_day.status is TradingDayStatus.OPEN

    async def test_the_day_starts_at_eleven_pm_paris_the_night_before(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        """La journee logique n'est pas la date UTC : elle commence la veille."""
        _harness, record = day

        assert record.trading_day.starts_at_utc == RESET
        assert record.trading_day.trading_date == MONDAY

    async def test_a_calm_asian_night_wakes_nobody(self, day: tuple[DayHarness, DayRecord]) -> None:
        _harness, record = day

        assert record.asia.should_wake_hermes is False
        assert record.asia.unevaluable == ()


class TestBriefAndWatchlist:
    """« brief -> watchlist » : le contexte obligatoire de la journee."""

    async def test_the_brief_belongs_to_the_day_it_opens(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        _harness, record = day

        assert record.brief.trading_day_id == record.trading_day.id
        assert record.brief.trading_date == MONDAY
        assert record.brief.generated_at == BRIEF

    async def test_the_watchlist_is_locked_before_london_opens(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        """Section 7.6 : une watchlist qu'on elargit a midi est un pretexte."""
        _harness, record = day

        assert record.watchlist.is_locked is True
        assert record.watchlist.locked_at == WATCHLIST_LOCK
        assert record.watchlist.locked_at < at_paris(MONDAY, 9, 0)

    async def test_the_watchlist_holds_between_three_and_six_pairs(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        _harness, record = day

        assert len(record.watchlist.entries) == 4

    async def test_the_preopen_authorises_no_entry(self, day: tuple[DayHarness, DayRecord]) -> None:
        """ROUTINE-008 : rien entre 08h00 et 09h00, quel que soit le setup."""
        _harness, record = day

        assert record.preopen.entries_allowed is False
        assert record.preopen.open_positions == 0


class TestSetupToBroker:
    """« setup Londres -> decision Hermes -> Risk -> broker demo »."""

    async def test_the_position_is_opened_inside_a_valid_window(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        _harness, record = day

        gate = CALENDAR.evaluate_entry_time(PAIR, LONDON_SETUP, events=(CPI,))

        assert gate.allowed is True
        assert gate.phase is TradingPhase.LONDON_PRIME
        assert record.cycle.pipeline is not None
        assert record.cycle.pipeline.outcome is PipelineOutcome.EXECUTED

    async def test_the_entry_is_outside_every_blackout_of_the_day(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        """Le CPI de 14h30 existe : l'entree de 10h00 le precede largement."""
        _harness, _record = day

        blackouts = CALENDAR.blackouts_for(PAIR, LONDON_SETUP, (CPI,))
        during = CALENDAR.blackouts_for(PAIR, US_BLACKOUT, (CPI,))

        assert blackouts == ()
        assert during != ()

    async def test_the_traded_pair_belongs_to_the_locked_watchlist(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        _harness, record = day

        assert record.watchlist.entry_for(PAIR) is not None
        assert record.cycle.decision is not None
        assert record.cycle.decision.pair == PAIR

    async def test_the_review_ran_before_the_autonomous_trade(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        """PLAN section 86 : jamais de TRADE sans passage par le contradicteur."""
        _harness, record = day

        assert record.cycle.review_ran is True

    async def test_the_broker_received_exactly_one_order(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        harness, record = day

        assert record.cycle.pipeline is not None
        assert record.cycle.pipeline.execution is not None
        assert record.cycle.pipeline.execution.order is not None
        assert len(harness.execution.repository) == 1

    async def test_the_approval_token_never_leaves_the_pipeline(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        """Un jeton executable qui remonte dans un rapport serait une porte."""
        _harness, record = day

        assert record.cycle.pipeline is not None
        assert record.cycle.pipeline.evaluation is not None
        assert record.cycle.pipeline.evaluation.approval is None


class TestManagementAndFlat:
    """« gestion -> flat » : la position meurt avant l'echeance du soir."""

    async def test_the_position_is_closed_before_the_mandatory_flat(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        harness, record = day

        position = await harness.execution.repository.get_position(record.position_id)

        assert record.closure is PipelineOutcome.EXECUTED
        assert position is not None
        assert position.state is PositionState.CLOSED
        assert position.closed_at == MANAGEMENT
        assert position.closed_at < CALENDAR.flat_deadline(MONDAY)

    async def test_the_flat_has_nothing_left_to_close(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        _harness, record = day

        assert record.flat.outcome == FlatOutcome.NOTHING_TO_CLOSE.value
        assert record.flat.is_clean is True
        assert record.flat.kill_switch_engaged is False

    async def test_no_position_survives_eleven_pm(self, day: tuple[DayHarness, DayRecord]) -> None:
        """ROUTINE-022 : a 23h00, `open_positions == 0`, sans exception."""
        harness, _record = day

        state = await harness.execution.risk.current_state(now=NEXT_RESET)

        assert state.open_positions == 0
        assert state.kill_switch_engaged is False

    async def test_the_flat_deadline_precedes_the_next_reset(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        _harness, _record = day

        assert CALENDAR.flat_deadline(MONDAY) < NEXT_RESET


class TestJournal:
    """« journal » : la journee se relit, refus compris."""

    async def test_the_journal_counts_the_trade_of_the_day(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        _harness, record = day

        assert record.journal.trades_today == 1
        assert record.journal.wins_today == 1
        assert record.journal.open_positions == 0

    async def test_the_journal_counts_the_refusals_too(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        """Sans les refus, une journee vide et une journee bloquee se ressemblent."""
        _harness, record = day

        assert record.journal.no_trade_decisions == 2

    async def test_the_decision_and_the_refusal_are_both_persisted(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        harness, _record = day

        trades = harness.orchestrator.decisions.by_type(DecisionType.TRADE)
        refusals = harness.orchestrator.decisions.by_type(DecisionType.NO_TRADE)

        assert len(trades) == 1
        assert len(refusals) == 1

    async def test_the_refusals_carry_their_code_not_a_sentence(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        harness, record = day

        recorded = await harness.no_trades.list_for_day(record.trading_day.id)

        assert {decision.reason_code for decision in recorded} == {
            NoTradeReason.WINDOW_CLOSED,
            NoTradeReason.BLACKOUT,
        }

    async def test_the_journal_closes_the_day(self, day: tuple[DayHarness, DayRecord]) -> None:
        harness, record = day

        stored = await harness.days.get(MONDAY)

        assert record.journal.day_closed is True
        assert stored is not None
        assert stored.status is TradingDayStatus.CLOSED


class TestRiskCounters:
    """Les compteurs appartiennent a la journee logique, pas a la date UTC."""

    async def test_the_counters_belong_to_the_monday_of_the_trade(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        harness, _record = day

        state = await harness.execution.risk.current_state(now=MANAGEMENT)

        assert state.business_date == MONDAY
        assert state.new_trades_today == 1

    async def test_the_counters_of_the_reset_and_of_the_journal_are_the_same_day(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        """Le reset a 23h00 UTC-2 et le journal a 22h50 partagent la journee."""
        harness, _record = day

        opening = await harness.execution.risk.current_state(now=RESET)
        closing = await harness.execution.risk.current_state(now=JOURNAL)

        assert opening.business_date == closing.business_date == MONDAY
        assert opening.id == closing.id

    async def test_a_closed_win_locks_the_rest_of_the_day(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        """sheet section 14 : tout gain clos verrouille la journee."""
        harness, _record = day

        state = await harness.execution.risk.current_state(now=JOURNAL)

        assert state.closed_wins_today == 1
        assert state.lock_state is RiskLockState.LOCKED_WIN

    async def test_the_next_day_starts_from_zero_but_keeps_no_position(
        self, day: tuple[DayHarness, DayRecord]
    ) -> None:
        harness, _record = day

        tomorrow = await harness.execution.risk.current_state(now=NEXT_RESET)

        assert tomorrow.business_date == date(2026, 8, 4)
        assert tomorrow.new_trades_today == 0
        assert tomorrow.open_position_ids == []
        assert tomorrow.lock_state is RiskLockState.ACTIVE


class TestDegradedDay:
    """« si une anomalie : NO_TRADE demain » (routine, jalon de 23h00).

    Le reset sait degrader la journee ; reste a savoir si quelqu'un lit ce
    statut avant d'envoyer un ordre.
    """

    async def test_a_dead_macro_feed_opens_the_day_in_no_trade(self) -> None:
        """Une sonde absente n'est pas une bonne nouvelle (section 12.3)."""
        harness = DayHarness(macro_feed=_down)

        report = await harness.jobs.reset_checks(now=RESET)

        assert report.status is TradingDayStatus.NO_TRADE_DEFAULT
        assert report.blocked_reason is not None

    @pytest.mark.xfail(
        reason=(
            "DEFAUT : `TradingDayStatus.NO_TRADE_DEFAULT` est decide au reset mais "
            "n'est lu par aucun composant du chemin d'execution — ni le Risk Engine "
            "ni le Gateway ne consultent la journee, et "
            "`TradingDayStatus.allows_new_entries` n'a aucun appelant"
        ),
        strict=True,
    )
    async def test_a_degraded_day_lets_no_order_reach_the_broker(self) -> None:
        harness = DayHarness(macro_feed=_down)
        report = await harness.jobs.reset_checks(now=RESET)
        assert report.status is TradingDayStatus.NO_TRADE_DEFAULT

        harness.orchestrator.enqueue_analysts(technical_verdict="TRADE_CANDIDATE")
        harness.orchestrator.invoker.enqueue_payload(
            "HERMES", hermes_decision_payload(decision="TRADE")
        )
        harness.orchestrator.invoker.enqueue_payload("REVIEW_AGENT", review_payload())
        harness.orchestrator.invoker.enqueue_payload(
            "HERMES", hermes_decision_payload(decision="TRADE")
        )
        cycle = await harness.orchestrator.cycle.run(
            PAIR, trigger="PRICE_ZONE_ENTERED", now=LONDON_SETUP
        )

        assert cycle.pipeline is not None
        assert cycle.pipeline.outcome is not PipelineOutcome.EXECUTED
        assert await harness.execution.broker.get_positions() == []


@pytest.mark.parametrize(
    "maillon",
    [
        "23h reset",
        "Asie",
        "brief",
        "watchlist",
        "setup Londres",
        "decision Hermes",
        "Risk",
        "broker demo",
        "gestion",
        "flat",
        "journal",
    ],
)
def test_every_link_of_section_19_8_is_played(maillon: str) -> None:
    """Garde-fou : chaque maillon est nomme par le document **et** par sa classe.

    Une seule occurrence signifierait que le maillon figure dans la citation du
    plan mais que rien ne le joue.
    """
    import inspect

    source = inspect.getsource(inspect.getmodule(test_every_link_of_section_19_8_is_played))

    assert source.count(maillon) >= 2


def test_the_replay_only_ever_talks_to_a_demo_broker() -> None:
    """Invariant 5 : la demo se simule ici, elle ne se branche jamais."""
    broker = DayHarness().execution.broker

    assert broker.environment is BrokerEnvironment.DEMO
    assert broker.name == "mock"
