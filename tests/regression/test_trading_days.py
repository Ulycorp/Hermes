"""Replays de journees types (plan enrichissement section 19.7).

    « Journees : CPI, NFP, BCE, FOMC, BoJ, RBA, range, tendance, vendredi,
      disconnect avant flat. »  (section 19.7)

Une classe par journee, un scenario deterministe par classe. Rejouer une
journee, c'est reconstruire ses instants avec le calendrier — jamais avec un
offset UTC code en dur — puis verifier le **comportement caracteristique** de
cette journee la : ce qu'elle interdit, ce qu'elle deplace, ce qu'elle
plafonne.

Aucun fichier de scenario : la journee est ecrite en Python, ou elle reste
lisible et ou une regle qui change casse le test au bon endroit. Le temps
n'est jamais patche ; chaque instant est un parametre.
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

import pytest

from apps.daily_routine.jobs import AsiaWakeReason, RoutineJobs
from apps.daily_routine.state_machine import can_advance, expected_state_for
from apps.flat_manager import FlatManager
from domain.enums import (
    Direction,
    DowRegime,
    IntradaySetupType,
    LiquidityTier,
    NoTradeReason,
    PostNewsState,
    RegulatorState,
    RiskLockState,
    RoutineState,
    TradingDayStatus,
    TradingPhase,
    TradingSession,
    TriangulationVerdict,
    VetoStrength,
)
from domain.models import Money, Pair, Price, TradingDay
from domain.models.postnews import MarketReaction, PostNewsLevels, PostNewsPlan
from engines.calendar import (
    ROUTINE_VERSION,
    ScheduledEvent,
    TradingCalendarService,
    blackout_window,
)
from engines.postnews import (
    advance,
    can_execute,
    fomc_entry_allowed,
    fomc_execution_deferred,
    fomc_milestones,
    start_plan,
)
from engines.risk import (
    RiskEngineConfig,
    SessionGateContext,
    evaluate_session_gates,
    evaluate_trade,
    final_risk_pct,
    start_business_day,
)
from engines.technical import RangeRegimeConfig, assess_range_regime
from infrastructure.routine import InMemoryTradingDayRepository
from tests.fixtures.execution import INSTRUMENT, make_proposal
from tests.fixtures.execution import NOW as EXECUTION_NOW
from tests.fixtures.execution import Harness as ExecutionHarness

D = Decimal

CALENDAR = TradingCalendarService()
RISK_CONFIG = RiskEngineConfig()
EQUITY = Money.of(D(100000), "EUR")

#: Journees de la semaine du 3 aout 2026, en heure d'ete (Paris = UTC+2).
MONDAY = date(2026, 8, 3)
TUESDAY = date(2026, 8, 4)
WEDNESDAY = date(2026, 8, 5)
THURSDAY = date(2026, 8, 6)
FRIDAY = date(2026, 8, 7)

EUR_USD = Pair("EUR_USD")
USD_JPY = Pair("USD_JPY")
AUD_USD = Pair("AUD_USD")
EUR_GBP = Pair("EUR_GBP")


def at_paris(day: date, hour: int, minute: int = 0) -> datetime:
    """Instant UTC d'une heure de Paris : le seul convertisseur autorise."""
    return CALENDAR.at_local(day, time(hour, minute))


def make_event(
    *,
    event_id: str,
    currency: str,
    category: str,
    at: datetime,
    tier: str = "TIER_1",
) -> ScheduledEvent:
    return ScheduledEvent(
        event_id=event_id,
        currency=currency,
        category=category,
        tier=tier,
        scheduled_at_utc=at,
    )


def make_reaction(event: ScheduledEvent, *, pair: Pair) -> MarketReaction:
    """Reaction lue apres la publication : dollar apprecie, taux confirme.

    La devise de l'evenement est la cotation de la paire : elle s'apprecie
    quand la paire baisse, d'ou `direction_pair=SHORT`.
    """
    return MarketReaction(
        source="replay",
        event_id=event.event_id,
        currency=event.currency,
        pair=pair,
        direction_currency=Direction.LONG,
        direction_pair=Direction.SHORT,
        two_year_yield_move_bp=D(9),
        amplitude=D("0.0035"),
        amplitude_atr=D("1.4"),
        held=True,
        retracement_pct=D(30),
        contradiction=False,
        surprise_proxy=D("1.4"),
        observed_from=event.scheduled_at_utc,
        observed_to=event.scheduled_at_utc + timedelta(minutes=45),
    )


def make_levels(event: ScheduledEvent, *, pair: Pair) -> PostNewsLevels:
    return PostNewsLevels(
        source="replay",
        event_id=event.event_id,
        pair=pair,
        post_news_high=Price(D("1.0850")),
        post_news_low=Price(D("1.0790")),
        impulse_origin=Price(D("1.0850")),
        first_retest_level=Price(D("1.0820")),
        computed_at=event.scheduled_at_utc + timedelta(minutes=45),
    )


def plan_up_to_retest(event: ScheduledEvent, *, pair: Pair) -> PostNewsPlan:
    """Deroule le protocole jusqu'a `WAIT_TECHNICAL_RETEST`, sans raccourci."""
    published = event.scheduled_at_utc
    plan = start_plan(event, pair=pair, at=published - timedelta(minutes=30))
    plan = advance(plan, to=PostNewsState.EVENT_RELEASED, at=published)
    plan = advance(plan, to=PostNewsState.SPIKE_OBSERVATION, at=published + timedelta(minutes=1))
    plan = advance(
        plan,
        to=PostNewsState.REACTION_ANALYSIS,
        at=published + timedelta(minutes=15),
        reaction=make_reaction(event, pair=pair),
    )
    plan = advance(plan, to=PostNewsState.PLAN_UPDATED, at=published + timedelta(minutes=45))
    return advance(
        plan,
        to=PostNewsState.WAIT_TECHNICAL_RETEST,
        at=published + timedelta(minutes=46),
        levels=make_levels(event, pair=pair),
        allowed_setups=(IntradaySetupType.INTRADAY_LEVEL_PULLBACK,),
        invalidation="retour sous 1.0790 : la lecture du chiffre est fausse",
    )


def session_context(
    *,
    pair: Pair,
    at: datetime,
    events: tuple[ScheduledEvent, ...] = (),
    in_watchlist: bool = True,
    veto: VetoStrength = VetoStrength.NONE,
    regulator: RegulatorState = RegulatorState.NORMAL,
) -> SessionGateContext:
    """Contexte des onze controles de session, deja calcule par ses proprietaires."""
    gate = CALENDAR.evaluate_entry_time(pair, at, events=events)
    proposal = make_proposal()
    references = (
        {
            "morning_brief_id": proposal.proposal_id,
            "watchlist_entry_id": proposal.proposal_id,
            "conditional_plan_id": proposal.proposal_id,
        }
        if in_watchlist
        else {}
    )
    return SessionGateContext(
        gate=gate,
        liquidity_tier=LiquidityTier.TIER_1,
        background_veto=veto,
        triangulation=TriangulationVerdict.COHERENT,
        regulator=regulator,
        trading_day_status=TradingDayStatus.OPEN,
        is_a_plus_setup=True,
        **references,  # type: ignore[arg-type]
    )


def make_trading_day(trading_date: date) -> TradingDay:
    starts, ends = CALENDAR.trading_day_bounds(trading_date)
    return TradingDay(
        source="replay",
        trading_date=trading_date,
        starts_at_utc=starts,
        ends_at_utc=ends,
        routine_version=ROUTINE_VERSION,
    )


def make_jobs(harness: ExecutionHarness) -> RoutineJobs:
    return RoutineJobs(harness.risk, CALENDAR, InMemoryTradingDayRepository())


class TestCpiDay:
    """« CPI » : publication US a 14h30, blackout 14h00-15h15.

    Le chiffre le plus regarde du mois tombe au milieu de la phase
    `US_NEWS_BLACKOUT`. La journee ne se joue donc pas sur la publication mais
    sur le retest qui la suit.
    """

    def test_no_entry_is_accepted_while_the_figure_is_being_published(self) -> None:
        cpi = make_event(
            event_id="us-cpi", currency="USD", category="US_TIER_1", at=at_paris(MONDAY, 14, 30)
        )

        gate = CALENDAR.evaluate_entry_time(EUR_USD, at_paris(MONDAY, 14, 30), events=(cpi,))

        assert gate.allowed is False
        assert NoTradeReason.BLACKOUT in gate.reasons
        assert gate.phase is TradingPhase.US_NEWS_BLACKOUT

    def test_the_silence_starts_thirty_minutes_before_the_release(self) -> None:
        """Le blackout se calcule depuis l'horaire reel, pas depuis un tableau."""
        cpi = make_event(
            event_id="us-cpi", currency="USD", category="US_TIER_1", at=at_paris(MONDAY, 14, 30)
        )

        window = blackout_window(cpi, config=CALENDAR.config)

        assert window is not None
        assert window.starts_at == at_paris(MONDAY, 14, 0)
        assert window.ends_at == at_paris(MONDAY, 15, 15)

    def test_the_plan_cannot_reach_ready_before_the_spike_is_over(self) -> None:
        """Section 10.1 : rien ne se lit avant T+15, donc rien ne s'execute."""
        cpi = make_event(
            event_id="us-cpi", currency="USD", category="US_TIER_1", at=at_paris(MONDAY, 14, 30)
        )
        published = cpi.scheduled_at_utc
        plan = start_plan(cpi, pair=EUR_USD, at=published - timedelta(minutes=30))
        plan = advance(plan, to=PostNewsState.EVENT_RELEASED, at=published)
        plan = advance(plan, to=PostNewsState.SPIKE_OBSERVATION, at=published)

        with pytest.raises(ValueError, match="lecture prematuree"):
            advance(
                plan,
                to=PostNewsState.REACTION_ANALYSIS,
                at=published + timedelta(minutes=14),
                reaction=make_reaction(cpi, pair=EUR_USD),
            )

    def test_no_shortcut_leads_from_the_release_to_an_executable_plan(self) -> None:
        cpi = make_event(
            event_id="us-cpi", currency="USD", category="US_TIER_1", at=at_paris(MONDAY, 14, 30)
        )
        published = cpi.scheduled_at_utc
        plan = start_plan(cpi, pair=EUR_USD, at=published - timedelta(minutes=30))
        plan = advance(plan, to=PostNewsState.EVENT_RELEASED, at=published)

        with pytest.raises(ValueError, match="transition post-news interdite"):
            advance(plan, to=PostNewsState.READY, at=published + timedelta(hours=1))

    def test_the_entry_happens_on_the_retest_once_the_window_reopens(self) -> None:
        """L'entree post-news existe, mais elle arrive apres le blackout."""
        cpi = make_event(
            event_id="us-cpi", currency="USD", category="US_TIER_1", at=at_paris(MONDAY, 14, 30)
        )
        waiting = plan_up_to_retest(cpi, pair=EUR_USD)
        retest_at = at_paris(MONDAY, 15, 20)

        ready = advance(waiting, to=PostNewsState.READY, at=retest_at, retest_confirmed=True)

        assert can_execute(ready.state) is True
        gate = CALENDAR.evaluate_entry_time(EUR_USD, retest_at, events=(cpi,))
        assert gate.allowed is True
        assert gate.phase is TradingPhase.LONDON_NY_OVERLAP

    def test_a_retest_that_was_never_seen_does_not_open_the_door(self) -> None:
        cpi = make_event(
            event_id="us-cpi", currency="USD", category="US_TIER_1", at=at_paris(MONDAY, 14, 30)
        )
        waiting = plan_up_to_retest(cpi, pair=EUR_USD)

        with pytest.raises(ValueError, match="READY refuse"):
            advance(waiting, to=PostNewsState.READY, at=at_paris(MONDAY, 15, 20))

    async def test_the_risk_engine_refuses_a_trade_sent_in_a_closed_phase(self) -> None:
        """La phase se lit sur l'horloge seule : aucun calendrier externe requis."""
        harness = ExecutionHarness()

        evaluation = await harness.risk.evaluate(
            make_proposal(), instrument=INSTRUMENT, now=at_paris(MONDAY, 14, 30)
        )

        assert evaluation.approved is False
        assert NoTradeReason.WINDOW_CLOSED.value in evaluation.rejected_codes


class TestNfpDay:
    """« NFP » : meme protocole que le CPI, mais un vendredi.

    L'entry lock de 17h00 s'ajoute au blackout : la fenetre de retest ne dure
    plus l'apres-midi entiere mais une heure quarante-cinq.
    """

    def test_no_entry_is_accepted_during_the_payrolls_blackout(self) -> None:
        nfp = make_event(
            event_id="us-nfp", currency="USD", category="US_TIER_1", at=at_paris(FRIDAY, 14, 30)
        )

        gate = CALENDAR.evaluate_entry_time(EUR_USD, at_paris(FRIDAY, 14, 35), events=(nfp,))

        assert gate.allowed is False
        assert NoTradeReason.BLACKOUT in gate.reasons

    def test_the_friday_lock_closes_the_afternoon_four_hours_and_a_half_early(self) -> None:
        assert CALENDAR.entry_lock(FRIDAY) == at_paris(FRIDAY, 17, 0)
        assert CALENDAR.entry_lock(MONDAY) == at_paris(MONDAY, 21, 30)

    def test_the_windows_of_the_day_are_truncated_at_the_lock(self) -> None:
        """Une fenetre qui deborde l'entry lock est coupee, pas conservee."""
        windows = CALENDAR.allowed_entry_windows(EUR_USD, FRIDAY)

        assert windows
        assert max(end for _start, end in windows) == CALENDAR.entry_lock(FRIDAY)

    def test_the_retest_window_shrinks_to_one_hour_forty_five(self) -> None:
        """Du bout du blackout (15h15) a l'entry lock (17h00) : 105 minutes."""
        nfp = make_event(
            event_id="us-nfp", currency="USD", category="US_TIER_1", at=at_paris(FRIDAY, 14, 30)
        )
        window = blackout_window(nfp, config=CALENDAR.config)

        assert window is not None
        remaining = CALENDAR.entry_lock(FRIDAY) - window.ends_at
        assert remaining == timedelta(minutes=105)

    def test_the_friday_regime_steps_the_risk_down_one_notch(self) -> None:
        """RISK-034 : un cran sur l'echelle, jamais un multiplicateur."""
        result = final_risk_pct(
            D("1.0"),
            session=TradingSession.OVERLAP,
            is_friday=True,
            veto=VetoStrength.NONE,
            regulator=RegulatorState.NORMAL,
            config=RISK_CONFIG,
        )

        assert result == D("0.75")

    def test_an_entry_after_five_pm_is_refused_even_with_the_news_digested(self) -> None:
        nfp = make_event(
            event_id="us-nfp", currency="USD", category="US_TIER_1", at=at_paris(FRIDAY, 14, 30)
        )

        gate = CALENDAR.evaluate_entry_time(EUR_USD, at_paris(FRIDAY, 17, 5), events=(nfp,))

        assert gate.allowed is False
        assert NoTradeReason.WINDOW_CLOSED in gate.reasons
        assert gate.seconds_to_entry_lock == 0


class TestEcbDay:
    """« BCE » : decision a 14h15, conference de presse a 14h45.

    Le blackout de sortie est plus long que celui d'une statistique — 75
    minutes contre 45 — parce que la digestion ne commence qu'apres la
    conference, pas apres le communique.
    """

    def test_the_exit_from_a_central_bank_blackout_lasts_seventy_five_minutes(self) -> None:
        decision = make_event(
            event_id="ecb-decision", currency="EUR", category="ECB", at=at_paris(THURSDAY, 14, 15)
        )
        statistic = make_event(
            event_id="us-cpi", currency="USD", category="US_TIER_1", at=at_paris(THURSDAY, 14, 30)
        )

        central_bank = blackout_window(decision, config=CALENDAR.config)
        release = blackout_window(statistic, config=CALENDAR.config)

        assert central_bank is not None
        assert release is not None
        assert central_bank.ends_at - decision.scheduled_at_utc == timedelta(minutes=75)
        assert release.ends_at - statistic.scheduled_at_utc == timedelta(minutes=45)

    def test_the_press_conference_keeps_the_pair_silent_past_the_decision(self) -> None:
        """A 15h45 la decision est digeree ; la conference ne l'est pas."""
        decision = make_event(
            event_id="ecb-decision", currency="EUR", category="ECB", at=at_paris(THURSDAY, 14, 15)
        )
        conference = make_event(
            event_id="ecb-press", currency="EUR", category="ECB", at=at_paris(THURSDAY, 14, 45)
        )
        at = at_paris(THURSDAY, 15, 45)

        decision_window = blackout_window(decision, config=CALENDAR.config)
        gate = CALENDAR.evaluate_entry_time(EUR_USD, at, events=(decision, conference))

        assert decision_window is not None
        assert decision_window.contains(at) is False
        assert gate.allowed is False
        assert NoTradeReason.BLACKOUT in gate.reasons
        assert gate.blackout_ends_at == at_paris(THURSDAY, 16, 0)

    def test_the_euro_pair_is_tradable_again_after_the_conference(self) -> None:
        decision = make_event(
            event_id="ecb-decision", currency="EUR", category="ECB", at=at_paris(THURSDAY, 14, 15)
        )
        conference = make_event(
            event_id="ecb-press", currency="EUR", category="ECB", at=at_paris(THURSDAY, 14, 45)
        )

        gate = CALENDAR.evaluate_entry_time(
            EUR_USD, at_paris(THURSDAY, 16, 5), events=(decision, conference)
        )

        assert gate.allowed is True
        assert gate.reasons == ()

    def test_a_pair_without_the_euro_is_untouched_by_the_ecb(self) -> None:
        """Le blackout suit la devise, pas l'heure : USD/JPY continue."""
        decision = make_event(
            event_id="ecb-decision", currency="EUR", category="ECB", at=at_paris(THURSDAY, 14, 15)
        )
        conference = make_event(
            event_id="ecb-press", currency="EUR", category="ECB", at=at_paris(THURSDAY, 14, 45)
        )
        at = at_paris(THURSDAY, 15, 45)

        gate = CALENDAR.evaluate_entry_time(USD_JPY, at, events=(decision, conference))

        assert gate.allowed is True
        assert CALENDAR.evaluate_entry_time(EUR_USD, at, events=(decision, conference)).allowed is (
            False
        )


class TestFomcDay:
    """« FOMC » : aucune entree USD apres 19h00, aucune execution le soir.

    « Une decision de banque centrale se lit le lendemain matin, pas dans les
    vingt minutes qui suivent le communique » (section 10.7).
    """

    def test_no_dollar_entry_is_accepted_after_seven_pm(self) -> None:
        before = fomc_entry_allowed(
            at=at_paris(WEDNESDAY, 18, 55),
            pair=EUR_USD,
            is_fomc_day=True,
            calendar=CALENDAR,
        )
        after = fomc_entry_allowed(
            at=at_paris(WEDNESDAY, 19, 5),
            pair=EUR_USD,
            is_fomc_day=True,
            calendar=CALENDAR,
        )

        assert before is True
        assert after is False

    def test_the_lock_only_covers_the_dollar(self) -> None:
        """La regle FOMC ne juge que l'USD ; la fenetre reste au calendrier."""
        allowed = fomc_entry_allowed(
            at=at_paris(WEDNESDAY, 19, 5),
            pair=EUR_GBP,
            is_fomc_day=True,
            calendar=CALENDAR,
        )

        assert allowed is True
        gate = CALENDAR.evaluate_entry_time(EUR_GBP, at_paris(WEDNESDAY, 19, 5))
        assert gate.allowed is False

    def test_a_day_without_fomc_is_not_locked_by_the_rule(self) -> None:
        allowed = fomc_entry_allowed(
            at=at_paris(WEDNESDAY, 19, 5),
            pair=EUR_USD,
            is_fomc_day=False,
            calendar=CALENDAR,
        )

        assert allowed is True

    def test_the_decision_is_never_executed_the_same_evening(self) -> None:
        """Meme apres la reanalyse de 21h00, la soiree reste fermee."""
        assert fomc_execution_deferred(calendar=CALENDAR) is True
        assert (
            fomc_entry_allowed(
                at=at_paris(WEDNESDAY, 21, 5),
                pair=EUR_USD,
                is_fomc_day=True,
                calendar=CALENDAR,
            )
            is False
        )

    def test_the_four_milestones_of_the_evening_are_ordered(self) -> None:
        milestones = fomc_milestones(WEDNESDAY, calendar=CALENDAR)

        assert [milestone.at for milestone in milestones] == [
            at_paris(WEDNESDAY, 19, 0),
            at_paris(WEDNESDAY, 20, 0),
            at_paris(WEDNESDAY, 20, 30),
            at_paris(WEDNESDAY, 21, 0),
        ]

    def test_the_reading_is_carried_to_the_next_morning_brief(self) -> None:
        """Report au brief du lendemain : la phase existe, et c'est la sienne."""
        next_morning = at_paris(THURSDAY, 7, 30)

        assert CALENDAR.trading_day_id(next_morning) == THURSDAY
        assert CALENDAR.current_phase(next_morning) is TradingPhase.MORNING_BRIEF


class TestBojNight:
    """« BoJ » : decision nocturne a horaire flottant, session asiatique.

    La Banque du Japon ne publie pas a heure fixe : le blackout doit suivre le
    `scheduled_at_utc` reel, sinon il protege la mauvaise demi-heure.
    """

    def test_the_night_belongs_to_the_asian_session(self) -> None:
        at = at_paris(WEDNESDAY, 4, 0)

        assert CALENDAR.current_session(at) is TradingSession.ASIA
        assert CALENDAR.current_phase(at) is TradingPhase.ASIA_SENTINEL

    def test_the_asian_session_caps_the_risk_at_half_a_percent(self) -> None:
        """RISK-033 : le spread nocturne rend une taille pleine indefendable."""
        full = final_risk_pct(
            D("1.0"),
            session=TradingSession.ASIA,
            is_friday=False,
            veto=VetoStrength.NONE,
            regulator=RegulatorState.NORMAL,
            config=RISK_CONFIG,
        )
        default = final_risk_pct(
            D("0.75"),
            session=TradingSession.ASIA,
            is_friday=False,
            veto=VetoStrength.NONE,
            regulator=RegulatorState.NORMAL,
            config=RISK_CONFIG,
        )

        assert full == D("0.5")
        assert default == D("0.5")

    def test_the_blackout_follows_the_real_schedule_not_a_typical_hour(self) -> None:
        at = at_paris(WEDNESDAY, 4, 0)
        late = make_event(
            event_id="boj-late", currency="JPY", category="BOJ", at=at_paris(WEDNESDAY, 4, 30)
        )
        early = make_event(
            event_id="boj-early", currency="JPY", category="BOJ", at=at_paris(WEDNESDAY, 3, 0)
        )

        with_late = CALENDAR.evaluate_entry_time(USD_JPY, at, events=(late,))
        with_early = CALENDAR.evaluate_entry_time(USD_JPY, at, events=(early,))

        assert NoTradeReason.BLACKOUT in with_late.reasons
        assert with_early.allowed is True

    async def test_the_sentinel_wakes_hermes_for_a_boj_decision(self) -> None:
        """Section 12.4 : la liste des motifs de reveil est fermee, BoJ y est."""
        jobs = make_jobs(ExecutionHarness())
        boj = make_event(
            event_id="boj", currency="JPY", category="BOJ", at=at_paris(WEDNESDAY, 4, 30)
        )

        report = await jobs.asia_sentinel(now=at_paris(WEDNESDAY, 4, 35), events=(boj,))

        assert report.should_wake_hermes is True
        assert report.wake_reasons == (AsiaWakeReason.BOJ,)


class TestRbaNight:
    """« RBA » : decision australienne vers 04h30, meme regime nocturne.

    Une publication australienne ne ferme pas le marche entier : elle ferme
    les paires qui portent l'AUD.
    """

    def test_an_australian_publication_only_silences_australian_pairs(self) -> None:
        at = at_paris(TUESDAY, 4, 30)
        rba = make_event(event_id="rba", currency="AUD", category="RBA", at=at)

        australian = CALENDAR.evaluate_entry_time(AUD_USD, at, events=(rba,))
        european = CALENDAR.evaluate_entry_time(EUR_USD, at, events=(rba,))

        assert australian.reasons == (NoTradeReason.BLACKOUT,)
        assert NoTradeReason.BLACKOUT not in european.reasons
        # EUR/USD n'est pas ouverte la nuit : elle est fermee par sa fenetre,
        # pas par la RBA — et les deux motifs ne se confondent pas.
        assert european.reasons == (NoTradeReason.WINDOW_CLOSED,)

    def test_the_night_risk_is_capped_like_any_asian_session(self) -> None:
        at = at_paris(TUESDAY, 4, 30)

        session = CALENDAR.current_session(at)

        assert session is TradingSession.ASIA
        assert final_risk_pct(
            D("1.0"),
            session=session,
            is_friday=False,
            veto=VetoStrength.NONE,
            regulator=RegulatorState.NORMAL,
            config=RISK_CONFIG,
        ) == D("0.5")

    async def test_the_sentinel_wakes_hermes_for_an_rba_decision(self) -> None:
        jobs = make_jobs(ExecutionHarness())
        rba = make_event(
            event_id="rba", currency="AUD", category="RBA", at=at_paris(TUESDAY, 4, 30)
        )

        report = await jobs.asia_sentinel(now=at_paris(TUESDAY, 4, 35), events=(rba,))

        assert report.wake_reasons == (AsiaWakeReason.RBA,)

    async def test_a_quiet_night_wakes_nobody(self) -> None:
        """Une nuit calme ne produit aucun reveil : c'est le cas nominal."""
        jobs = make_jobs(ExecutionHarness())

        report = await jobs.asia_sentinel(now=at_paris(TUESDAY, 4, 35))

        assert report.should_wake_hermes is False
        assert report.wake_reasons == ()


class TestRangeDay:
    """« range » : Dow neutre et Band Width faible — NO_TRADE toute la journee.

    Les deux conditions sont conjointes et le gate est dur : aucun score de
    qualite ne le compense, aucune fenetre ouverte ne le leve.
    """

    def test_a_neutral_dow_with_compressed_bands_closes_the_day(self) -> None:
        assessment = assess_range_regime(
            dow_regime=DowRegime.RANGE,
            band_width_percentile=D("0.10"),
            config=RangeRegimeConfig(),
        )

        assert assessment.verdict == "RANGE_BLOCKED"
        assert assessment.allows_new_entries is False
        assert assessment.reasons == (NoTradeReason.RANGE_REGIME,)

    @pytest.mark.parametrize("local_hour", [10, 12, 16, 19])
    def test_no_open_window_of_the_day_lifts_the_range_gate(self, local_hour: int) -> None:
        """L'horloge autorise, le regime refuse : la journee reste sans trade."""
        at = at_paris(MONDAY, local_hour)
        assessment = assess_range_regime(
            dow_regime=DowRegime.RANGE,
            band_width_percentile=D("0.05"),
            config=RangeRegimeConfig(),
        )

        gate = CALENDAR.evaluate_entry_time(EUR_USD, at)

        assert gate.allowed is True
        assert assessment.allows_new_entries is False

    def test_an_unmeasurable_compression_does_not_open_the_day(self) -> None:
        """TECH-045 : ne pas savoir mesurer un range ne prouve pas son absence."""
        assessment = assess_range_regime(
            dow_regime=DowRegime.RANGE,
            band_width_percentile=None,
            config=RangeRegimeConfig(),
        )

        assert assessment.verdict == "UNKNOWN"
        assert assessment.allows_new_entries is False
        assert assessment.reasons == ()

    def test_a_directional_dow_lifts_the_gate_without_any_measure(self) -> None:
        assessment = assess_range_regime(
            dow_regime=DowRegime.BULLISH,
            band_width_percentile=None,
            config=RangeRegimeConfig(),
        )

        assert assessment.allows_new_entries is True


class TestTrendDay:
    """« tendance » : un setup complet traverse les onze controles de session.

    C'est le cas heureux, et il doit rester atteignable : un systeme qui
    refuse tout est aussi faux qu'un systeme qui accepte tout.
    """

    def test_a_complete_setup_clears_every_session_gate(self) -> None:
        context = session_context(pair=EUR_USD, at=at_paris(MONDAY, 10, 0))

        reasons = evaluate_session_gates(context)

        assert reasons == ()
        assert context.gate.allowed is True
        assert context.session is TradingSession.LONDON

    def test_the_risk_engine_approves_the_trend_setup(self) -> None:
        at = at_paris(MONDAY, 10, 0)
        state = start_business_day(None, business_date=MONDAY, equity=EQUITY, config=RISK_CONFIG)

        evaluation = evaluate_trade(
            state,
            make_proposal(),
            config=RISK_CONFIG,
            as_of=at,
            instrument=INSTRUMENT,
            session_context=session_context(pair=EUR_USD, at=at),
        )

        assert evaluation.approved is True
        assert evaluation.computed_rr == D(2)
        assert evaluation.risk_pct == D("1.0")

    def test_the_directional_regime_leaves_the_technical_gate_open(self) -> None:
        assessment = assess_range_regime(
            dow_regime=DowRegime.BULLISH,
            band_width_percentile=D("0.80"),
            config=RangeRegimeConfig(),
        )

        assert assessment.verdict == "TRADABLE"

    def test_the_same_setup_outside_the_watchlist_is_refused(self) -> None:
        """ROUTINE-007 : une paire hors watchlist n'a pas de journee a trader."""
        at = at_paris(MONDAY, 10, 0)
        state = start_business_day(None, business_date=MONDAY, equity=EQUITY, config=RISK_CONFIG)

        evaluation = evaluate_trade(
            state,
            make_proposal(),
            config=RISK_CONFIG,
            as_of=at,
            instrument=INSTRUMENT,
            session_context=session_context(pair=EUR_USD, at=at, in_watchlist=False),
        )

        assert evaluation.approved is False
        assert NoTradeReason.NOT_IN_WATCHLIST.value in evaluation.rejected_codes

    def test_a_hard_veto_beats_a_perfect_setup(self) -> None:
        at = at_paris(MONDAY, 10, 0)
        state = start_business_day(None, business_date=MONDAY, equity=EQUITY, config=RISK_CONFIG)

        evaluation = evaluate_trade(
            state,
            make_proposal(quality_score=100),
            config=RISK_CONFIG,
            as_of=at,
            instrument=INSTRUMENT,
            session_context=session_context(pair=EUR_USD, at=at, veto=VetoStrength.HARD),
        )

        assert evaluation.approved is False
        assert NoTradeReason.BACKGROUND_VETO.value in evaluation.rejected_codes


class TestFridayDay:
    """« vendredi » : entry lock 17h00, flat 21h00, revue hebdomadaire ensuite.

    Le vendredi n'est pas une journee normale raccourcie : ses trois jalons
    bougent ensemble, et la semaine se relit apres le flat.
    """

    def test_the_three_end_of_day_milestones_move_together(self) -> None:
        assert CALENDAR.entry_lock(FRIDAY) == at_paris(FRIDAY, 17, 0)
        assert CALENDAR.pre_flat(FRIDAY) == at_paris(FRIDAY, 20, 45)
        assert CALENDAR.flat_deadline(FRIDAY) == at_paris(FRIDAY, 21, 0)

    def test_the_friday_regime_is_active_all_day(self) -> None:
        assert CALENDAR.is_friday_rule_active(at_paris(FRIDAY, 10, 0)) is True
        assert CALENDAR.is_friday_rule_active(at_paris(MONDAY, 10, 0)) is False

    def test_after_the_flat_the_day_moves_to_the_weekly_review(self) -> None:
        """Section 12.16 : la revue hebdomadaire n'existe que le vendredi."""
        friday_evening = CALENDAR.current_phase(at_paris(FRIDAY, 21, 30))
        monday_evening = CALENDAR.current_phase(at_paris(MONDAY, 22, 50))

        assert friday_evening is TradingPhase.WEEKLY_REVIEW
        assert monday_evening is TradingPhase.JOURNAL

    def test_the_weekly_review_follows_the_journal_and_never_precedes_it(self) -> None:
        assert can_advance(RoutineState.JOURNALING, RoutineState.WEEKLY_REVIEW) is True
        assert can_advance(RoutineState.FLATTENING, RoutineState.WEEKLY_REVIEW) is False
        assert expected_state_for(TradingPhase.WEEKLY_REVIEW) is RoutineState.WEEKLY_REVIEW

    def test_an_entry_after_the_lock_is_refused_by_the_clock_alone(self) -> None:
        gate = CALENDAR.evaluate_entry_time(EUR_USD, at_paris(FRIDAY, 17, 30))

        assert gate.allowed is False
        assert gate.reasons == (NoTradeReason.WINDOW_CLOSED,)
        assert gate.phase is TradingPhase.ENTRY_CLOSED

    def test_the_time_stop_never_survives_the_friday_flat(self) -> None:
        """Section 14.2 : « aucune prolongation au-dela du flat »."""
        opened_at = at_paris(FRIDAY, 16, 0)

        deadline = CALENDAR.time_stop_deadline(opened_at)

        assert deadline <= CALENDAR.flat_deadline(FRIDAY)

    async def test_the_risk_engine_refuses_a_trade_after_the_friday_lock(self) -> None:
        harness = ExecutionHarness()

        evaluation = await harness.risk.evaluate(
            make_proposal(), instrument=INSTRUMENT, now=at_paris(FRIDAY, 20, 0)
        )

        assert evaluation.approved is False
        assert NoTradeReason.WINDOW_CLOSED.value in evaluation.rejected_codes


class TestDisconnectBeforeFlat:
    """« disconnect avant flat » : broker injoignable a l'heure de fermeture.

    Le flat echoue, le kill switch s'engage, et la position **reste declaree
    ouverte** : l'abandon silencieux serait le seul resultat inacceptable.
    """

    async def test_the_flat_fails_when_the_broker_is_unreachable(self) -> None:
        harness = ExecutionHarness()
        manager = await self._manager_with_open_position(harness)
        harness.broker.disconnect()

        operation = await manager.run(
            now=at_paris(MONDAY, 22, 45), trading_day=make_trading_day(MONDAY)
        )

        assert operation.outcome == "FAILED"
        assert operation.is_clean is False
        assert operation.positions_after == 1

    async def test_a_failed_flat_engages_the_kill_switch(self) -> None:
        """Section 14.3 : l'echec du flat est un incident, pas un contretemps."""
        harness = ExecutionHarness()
        manager = await self._manager_with_open_position(harness)
        harness.broker.disconnect()

        operation = await manager.run(
            now=at_paris(MONDAY, 22, 45), trading_day=make_trading_day(MONDAY)
        )

        assert operation.kill_switch_engaged is True
        state = await harness.risk.current_state(now=at_paris(MONDAY, 22, 45))
        assert state.lock_state is RiskLockState.KILL_SWITCH

    async def test_the_position_is_never_abandoned_in_silence(self) -> None:
        harness = ExecutionHarness()
        manager = await self._manager_with_open_position(harness)
        harness.broker.disconnect()

        operation = await manager.run(
            now=at_paris(MONDAY, 22, 45), trading_day=make_trading_day(MONDAY)
        )

        assert len(await harness.repository.list_open_positions()) == 1
        assert any(failure.startswith("CLOSE_FAILED") for failure in operation.failures)
        assert "BROKER_UNREACHABLE" in operation.failures

    async def test_the_verification_at_ten_fifty_confirms_the_incident(self) -> None:
        """Le broker fait foi, pas le compte rendu de 22h45."""
        harness = ExecutionHarness()
        manager = await self._manager_with_open_position(harness)
        harness.broker.disconnect()
        operation = await manager.run(
            now=at_paris(MONDAY, 22, 45), trading_day=make_trading_day(MONDAY)
        )

        verified = await manager.verify(operation, now=at_paris(MONDAY, 22, 50))

        assert verified.positions_after == 1
        assert any(failure.startswith("VERIFICATION") for failure in verified.failures)
        assert verified.kill_switch_engaged is True

    async def test_reconnecting_after_the_deadline_does_not_release_the_lock(self) -> None:
        """RISK-021 : la liberation reste manuelle, meme si tout redevient vert."""
        harness = ExecutionHarness()
        manager = await self._manager_with_open_position(harness)
        harness.broker.disconnect()
        await manager.run(now=at_paris(MONDAY, 22, 45), trading_day=make_trading_day(MONDAY))

        harness.broker.reconnect()
        state = await harness.risk.current_state(now=at_paris(MONDAY, 22, 55))

        assert state.lock_state is RiskLockState.KILL_SWITCH

    async def test_a_reachable_broker_closes_the_day_cleanly(self) -> None:
        """Contre-epreuve : sans panne, la meme sequence ferme tout."""
        harness = ExecutionHarness()
        manager = await self._manager_with_open_position(harness)

        operation = await manager.run(
            now=at_paris(MONDAY, 22, 45), trading_day=make_trading_day(MONDAY)
        )

        assert operation.outcome == "CLOSED"
        assert operation.kill_switch_engaged is False
        assert await harness.repository.list_open_positions() == []

    @staticmethod
    async def _manager_with_open_position(harness: ExecutionHarness) -> FlatManager:
        """Journee ordinaire : une position ouverte le matin, toujours la le soir."""
        request = await harness.approved_request()
        result = await harness.gateway.execute(request, now=EXECUTION_NOW)
        assert result.position_id is not None
        return FlatManager(
            CALENDAR,
            harness.risk,
            harness.gateway,
            harness.repository,
            reconciliation=harness.reconciliation,
        )


@pytest.mark.parametrize(
    "journee",
    [
        "CPI",
        "NFP",
        "BCE",
        "FOMC",
        "BoJ",
        "RBA",
        "range",
        "tendance",
        "vendredi",
        "disconnect avant flat",
    ],
)
def test_every_replay_of_section_19_7_has_its_day(journee: str) -> None:
    """Garde-fou : les dix journees du document sont couvertes, nommement."""
    import inspect

    source = inspect.getsource(inspect.getmodule(test_every_replay_of_section_19_7_has_its_day))

    assert f"« {journee} »" in source
