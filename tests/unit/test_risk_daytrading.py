"""Risk Engine enrichi day trading (plan sections 11.3 a 11.8, 17.1 a 17.3).

Quatre couches s'ajoutent au moteur de sheet.md, toutes deterministes : les
crans et plafonds du risque final, le regulateur statistique, les onze
controles de session, et la journee logique du calendrier.

Le fil conducteur de ce fichier est le meme partout : **rien ne descend hors
de l'echelle**. Un plafond de session, un cran du vendredi, un veto de fond et
un multiplicateur de regulateur peuvent s'empiler, mais la sortie appartient
toujours a l'ensemble ferme des quatre paliers finaux — ou n'existe pas.

`NOW` est local a ce fichier et ne vaut ni le `NOW` de `tests/fixtures/
execution.py` ni celui de `tests/fixtures/watcher.py` : les controles de
session ont besoin d'un instant qui tombe en pleine fenetre de Londres.
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from domain.enums import (
    LiquidityTier,
    NoTradeReason,
    RegulatorState,
    TradingDayStatus,
    TradingPhase,
    TradingSession,
    TriangulationVerdict,
    VetoStrength,
)
from domain.models import Money, Pair, RiskState, TradingGateEvaluation
from engines.calendar import ScheduledEvent, TradingCalendarService
from engines.risk import (
    FLAT_VIOLATION,
    RiskEngineConfig,
    SessionGateContext,
    background_veto_cap,
    bootstrap_confidence_interval,
    business_date_for,
    check_flat_compliance,
    evaluate_regulator,
    evaluate_session_gates,
    final_risk_pct,
    friday_step_down,
    register_order_placed,
    session_cap,
    start_business_day,
    statistical_multiplier,
)

D = Decimal
CONFIG = RiskEngineConfig()
CALENDAR = TradingCalendarService()
PAIR = Pair("EUR_USD")
EQUITY = Money.of(D(100000), "EUR")

#: Lundi 3 aout 2026, 10h00 Paris (heure d'ete : 08:00 UTC). Phase
#: `LONDON_PRIME`, session `LONDON`, fenetre EUR/USD ouverte, aucun blackout :
#: l'instant ou les onze controles passent tous.
NOW = datetime(2026, 8, 3, 8, 0, tzinfo=UTC)
DAY = date(2026, 8, 3)

#: Lundi 06h00 Paris : phase `ASIA_SENTINEL`, donc **avant** le Morning Brief.
ASIA_NOW = datetime(2026, 8, 3, 4, 0, tzinfo=UTC)
#: Paire Asie-Pacifique : sa fenetre 01h00-09h00 est ouverte a 06h00 Paris,
#: alors que celle d'EUR/USD ne le sera qu'a 09h00.
ASIA_PAIR = Pair("AUD_JPY")

#: Historique de 40 R nets d'esperance nulle, cycle de -2 a +2. Ni gagnant ni
#: perdant : ce qu'on y mesure est la reproductibilite, pas le verdict.
MIXED_HISTORY = [D(index % 5) - D(2) for index in range(40)]


def fresh_state() -> RiskState:
    return start_business_day(None, business_date=DAY, equity=EQUITY, config=CONFIG)


def make_gate(
    *,
    pair: Pair = PAIR,
    at: datetime = NOW,
    events: Sequence[ScheduledEvent] = (),
    min_seconds_before_flat: int = 0,
) -> TradingGateEvaluation:
    """Verdict horaire produit par le calendrier, jamais fabrique a la main."""
    return CALENDAR.evaluate_entry_time(
        pair, at, events=events, min_seconds_before_flat=min_seconds_before_flat
    )


def make_context(**overrides: object) -> SessionGateContext:
    """Contexte parfaitement conforme : aucun des onze controles ne refuse."""
    base: dict[str, object] = {
        "gate": make_gate(),
        "liquidity_tier": LiquidityTier.TIER_1,
        "morning_brief_id": uuid4(),
        "watchlist_entry_id": uuid4(),
        "conditional_plan_id": uuid4(),
        "trading_day_status": TradingDayStatus.OPEN,
        "is_a_plus_setup": True,
    }
    base.update(overrides)
    return SessionGateContext(**base)


def full_chain(
    base: Decimal,
    *,
    session: TradingSession = TradingSession.LONDON,
    is_friday: bool = False,
    veto: VetoStrength = VetoStrength.NONE,
    regulator: RegulatorState = RegulatorState.NORMAL,
) -> Decimal | None:
    """Chaine complete du risque final, avec des freins neutres par defaut."""
    return final_risk_pct(
        base,
        session=session,
        is_friday=is_friday,
        veto=veto,
        regulator=regulator,
        config=CONFIG,
    )


class TestAsianSessionCap:
    """§11.3, RISK-033 : « la session asiatique plafonne a 0,5 % ».

    Le spread nocturne et la liquidite y transforment une taille pleine en
    pari sur l'execution.
    """

    def test_a_full_size_is_halved_in_asia(self) -> None:
        assert session_cap(D("1.0"), TradingSession.ASIA, config=CONFIG) == D("0.5")

    def test_london_leaves_the_full_size_untouched(self) -> None:
        assert session_cap(D("1.0"), TradingSession.LONDON, config=CONFIG) == D("1.0")

    def test_a_session_without_a_configured_cap_changes_nothing(self) -> None:
        for session in (TradingSession.OVERLAP, TradingSession.NEW_YORK):
            assert session_cap(D("1.0"), session, config=CONFIG) == D("1.0")

    def test_the_cap_never_raises_a_level_already_lowered(self) -> None:
        """Un plafond plafonne ; il ne remonte jamais rien."""
        assert session_cap(D("0.5"), TradingSession.ASIA, config=CONFIG) == D("0.5")

    def test_the_whole_chain_caps_an_asian_entry(self) -> None:
        assert full_chain(D("1.0"), session=TradingSession.ASIA) == D("0.5")

    def test_the_whole_chain_keeps_a_london_entry_at_full_size(self) -> None:
        assert full_chain(D("1.0"), session=TradingSession.LONDON) == D("1.0")


class TestFridayStepDown:
    """§11.4, RISK-034 : « 1,0 -> 0,75 ; 0,75 -> 0,5 ; 0,5 -> 0,5 »."""

    @pytest.mark.parametrize(
        ("base", "expected"),
        [("1.0", "0.75"), ("0.75", "0.5"), ("0.5", "0.5")],
    )
    def test_the_step_walks_down_the_base_ladder(self, base: str, expected: str) -> None:
        assert friday_step_down(D(base)) == D(expected)

    def test_the_step_is_not_a_multiplier(self) -> None:
        """0,75 x 0,75 donnerait 0,5625, une valeur qu'aucun document n'ecrit."""
        assert friday_step_down(D("0.75")) == D("0.5")

    def test_the_floor_is_never_crossed_by_the_friday_rule_alone(self) -> None:
        """Le vendredi reduit l'exposition, il n'interdit pas de trader."""
        assert full_chain(D("0.5"), is_friday=True) == D("0.5")

    def test_the_step_applies_to_the_base_before_the_session_cap(self) -> None:
        """Un vendredi asiatique ne doit pas reduire deux fois la meme contrainte.

        1,0 -> cran du vendredi 0,75 -> plafond asiatique 0,5. Appliquer le
        cran au resultat plafonne rendrait 0,5 -> 0,5 par un autre chemin, mais
        1,0 -> 0,5 -> 0,25 des que le regulateur s'en melerait.
        """
        assert full_chain(D("1.0"), session=TradingSession.ASIA, is_friday=True) == D("0.5")

    def test_a_normal_day_leaves_the_base_intact(self) -> None:
        assert full_chain(D("1.0"), is_friday=False) == D("1.0")


class TestBackgroundVeto:
    """§11.5, RISK-035 : « le biais de fond ne declenche jamais un trade ».

    Il ne sait que freiner : SOFT plafonne a 0,5 %, HARD refuse.
    """

    def test_a_soft_veto_caps_at_the_minimum_base_level(self) -> None:
        assert background_veto_cap(D("1.0"), VetoStrength.SOFT) == D("0.5")

    def test_a_hard_veto_refuses_instead_of_returning_zero(self) -> None:
        """`None` est un refus : un zero se transformerait en taille nulle."""
        assert background_veto_cap(D("1.0"), VetoStrength.HARD) is None

    def test_no_veto_leaves_the_level_untouched(self) -> None:
        assert background_veto_cap(D("1.0"), VetoStrength.NONE) == D("1.0")

    def test_a_soft_veto_never_raises_a_smaller_level(self) -> None:
        assert background_veto_cap(D("0.5"), VetoStrength.SOFT) == D("0.5")

    def test_a_soft_veto_caps_the_whole_chain(self) -> None:
        assert full_chain(D("1.0"), veto=VetoStrength.SOFT) == D("0.5")

    def test_a_hard_veto_ends_the_whole_chain(self) -> None:
        assert full_chain(D("1.0"), veto=VetoStrength.HARD) is None


class TestRegulatorMultiplier:
    """§11.6, RISK-036/037 : NORMAL x1,0 ; REDUCED x0,5 ; STOPPED_REVIEW x0."""

    def test_the_three_states_carry_the_three_documented_multipliers(self) -> None:
        assert statistical_multiplier(RegulatorState.NORMAL) == D(1)
        assert statistical_multiplier(RegulatorState.REDUCED) == D("0.5")
        assert statistical_multiplier(RegulatorState.STOPPED_REVIEW) == D(0)

    def test_a_normal_regulator_changes_nothing(self) -> None:
        assert full_chain(D("1.0"), regulator=RegulatorState.NORMAL) == D("1.0")

    def test_a_reduced_regulator_halves_the_level(self) -> None:
        assert full_chain(D("1.0"), regulator=RegulatorState.REDUCED) == D("0.5")

    def test_a_stopped_regulator_produces_no_trade_at_all(self) -> None:
        """x0 ne descend pas a un palier minuscule : il n'y a plus de trade."""
        assert full_chain(D("1.0"), regulator=RegulatorState.STOPPED_REVIEW) is None


class TestFinalRiskScale:
    """RISK-039 : quatre paliers finaux, arrondi toujours vers le bas.

    Les trois paliers de sheet §7 bornent le risque de **base**. Le risque
    **final** en derive et garde sa valeur exacte : seule la taille de
    position sera arrondie, aux contraintes du broker.
    """

    def test_three_eighths_is_a_legitimate_final_risk(self) -> None:
        """0,75 % reduit de moitie par le regulateur vaut exactement 0,375 %.

        Arrondir ce pourcentage reviendrait a arrondir deux fois — la seule
        quantification legitime est celle des unites, faite au sizing.
        """
        result = full_chain(D("0.75"), regulator=RegulatorState.REDUCED)

        assert result == D("0.375")

    def test_the_regulator_halves_every_base_level_exactly(self) -> None:
        assert full_chain(D("1.0"), regulator=RegulatorState.REDUCED) == D("0.5")
        assert full_chain(D("0.75"), regulator=RegulatorState.REDUCED) == D("0.375")
        assert full_chain(D("0.5"), regulator=RegulatorState.REDUCED) == D("0.25")

    def test_a_stopped_regulator_is_a_refusal_not_a_zero(self) -> None:
        """Zero risque n'est pas un trade de taille nulle : c'est pas de trade."""
        assert full_chain(D("1.0"), regulator=RegulatorState.STOPPED_REVIEW) is None

    def test_every_brake_at_once_still_lands_on_an_achievable_level(self) -> None:
        """Vendredi + asiatique + veto SOFT + regulateur reduit = 0,25 %."""
        result = full_chain(
            D("0.5"),
            session=TradingSession.ASIA,
            is_friday=True,
            veto=VetoStrength.SOFT,
            regulator=RegulatorState.REDUCED,
        )

        assert result == D("0.25")

    def test_an_off_ladder_base_is_a_bypass_not_a_typo(self) -> None:
        """Le classifieur est le seul producteur legitime du palier de base."""
        with pytest.raises(ValueError, match="RISK-003"):
            full_chain(D("0.6"))

    def test_a_reduced_trade_reserves_what_it_really_risks(self) -> None:
        """Le budget journalier suit le risque reel, pas le palier de base.

        0,375 % de 100 000 EUR = 375 EUR. Reserver 250 ou 500 fausserait le
        budget de la journee a chaque reduction du regulateur.
        """
        state = register_order_placed(
            fresh_state(), order_id="reduit", risk_pct=D("0.375"), config=CONFIG, at=NOW
        )

        assert state.daily_risk_reserved == Money.of(D(375), "EUR")

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(
        base=st.sampled_from(CONFIG.allowed_risk_levels),
        session=st.sampled_from(list(TradingSession)),
        friday=st.booleans(),
        veto=st.sampled_from(list(VetoStrength)),
        regulator=st.sampled_from(list(RegulatorState)),
    )
    def test_the_output_always_belongs_to_the_closed_final_scale(
        self,
        base: Decimal,
        session: TradingSession,
        friday: bool,
        veto: VetoStrength,
        regulator: RegulatorState,
    ) -> None:
        """L'ensemble des risques possibles reste fini, donc auditable.

        Il n'est pas impose mais **derive** : paliers de base x coefficients
        du regulateur. C'est ce qui rend la statistique comparable d'un mois
        sur l'autre sans arrondir le pourcentage.
        """
        result = full_chain(base, session=session, is_friday=friday, veto=veto, regulator=regulator)

        assert result is None or result in CONFIG.achievable_final_risk_levels

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(
        base=st.sampled_from(CONFIG.allowed_risk_levels),
        session=st.sampled_from(list(TradingSession)),
        friday=st.booleans(),
        veto=st.sampled_from(list(VetoStrength)),
        regulator=st.sampled_from(list(RegulatorState)),
    )
    def test_a_brake_can_only_lower_the_risk(
        self,
        base: Decimal,
        session: TradingSession,
        friday: bool,
        veto: VetoStrength,
        regulator: RegulatorState,
    ) -> None:
        """Aucune combinaison de freins ne peut remonter le risque."""
        result = full_chain(base, session=session, is_friday=friday, veto=veto, regulator=regulator)

        assert result is None or result <= base


class TestFrozenLadders:
    """sheet §58 : « les plafonds ne sont pas des parametres ».

    Les paliers de **base** restent geles. L'ensemble des risques finaux, lui,
    n'est pas un parametre du tout : il se **derive** de ces paliers et des
    coefficients du regulateur, donc il ne peut ni etre elargi ni etre
    contourne par configuration.
    """

    def test_the_achievable_set_is_derived_not_configured(self) -> None:
        assert CONFIG.achievable_final_risk_levels == {
            D("0.25"),
            D("0.375"),
            D("0.5"),
            D("0.75"),
            D("1.0"),
        }
        assert "achievable_final_risk_levels" not in RiskEngineConfig.model_fields

    def test_an_arbitrary_percentage_is_still_refused(self) -> None:
        """0,6 % ne vient d'aucune combinaison legitime (esprit de RISK-003)."""
        with pytest.raises(ValueError, match="RISK-003"):
            register_order_placed(
                fresh_state(), order_id="libre", risk_pct=D("0.6"), config=CONFIG, at=NOW
            )

    def test_a_session_cap_must_be_a_base_level(self) -> None:
        """Un plafond hors echelle de base casserait la derivation de l'ensemble."""
        with pytest.raises(ValueError, match="RISK-033"):
            RiskEngineConfig(session_risk_caps={TradingSession.ASIA: D("0.3")})

    def test_the_base_ladder_is_still_frozen(self) -> None:
        with pytest.raises(ValueError, match="RISK-023"):
            RiskEngineConfig(trade_risk_max_pct=D("2.0"))

    def test_a_session_cap_outside_the_base_ladder_is_refused(self) -> None:
        """Un plafond hors echelle de base casserait la derivation de l'ensemble."""
        with pytest.raises(ValueError, match="RISK-033"):
            RiskEngineConfig(session_risk_caps={TradingSession.ASIA: D("0.6")})

    def test_the_regulator_thresholds_must_stay_ordered(self) -> None:
        """L'echantillon de reduction precede celui de l'arret, ou rien n'a de sens."""
        with pytest.raises(ValueError, match="RISK-036"):
            RiskEngineConfig(regulator_reduced_sample=40, regulator_stopped_sample=30)


class TestStatisticalRegulator:
    """§17.2 : « rien ne se conclut sous 30 trades ».

    Le critere n'est pas « l'esperance est negative » mais « la borne
    superieure de l'intervalle de confiance est negative ».
    """

    def test_a_short_sample_concludes_nothing(self) -> None:
        state = evaluate_regulator([D(-1)] * 29, trading_date=DAY, at=NOW, config=CONFIG)

        assert state.state is RegulatorState.NORMAL
        assert state.multiplier == D(1)
        assert "echantillon insuffisant" in state.reason
        assert state.sample_30 is None

    def test_an_empty_history_is_not_a_verdict_either(self) -> None:
        state = evaluate_regulator([], trading_date=DAY, at=NOW, config=CONFIG)

        assert state.state is RegulatorState.NORMAL
        assert "echantillon insuffisant" in state.reason

    def test_thirty_clearly_losing_trades_halve_the_risk(self) -> None:
        state = evaluate_regulator([D(-1)] * 30, trading_date=DAY, at=NOW, config=CONFIG)

        assert state.state is RegulatorState.REDUCED
        assert state.multiplier == D("0.5")
        assert state.sample_30 is not None
        assert state.sample_40 is None

    def test_forty_clearly_losing_trades_stop_the_system(self) -> None:
        """L'arret prime sur la reduction, sinon 40 trades negatifs ne coutent
        qu'une division par deux."""
        state = evaluate_regulator([D(-1)] * 40, trading_date=DAY, at=NOW, config=CONFIG)

        assert state.state is RegulatorState.STOPPED_REVIEW
        assert state.multiplier == D(0)
        assert state.sample_40 is not None

    def test_a_clearly_winning_series_stays_normal(self) -> None:
        state = evaluate_regulator([D(1)] * 40, trading_date=DAY, at=NOW, config=CONFIG)

        assert state.state is RegulatorState.NORMAL
        assert state.multiplier == D(1)
        assert "echantillon insuffisant" not in state.reason

    def test_a_negative_expectancy_without_significance_stays_normal(self) -> None:
        """Une esperance de -0,05 R dont l'IC traverse zero ne prouve rien."""
        samples = [D(-1) if index % 2 else D("0.9") for index in range(30)]

        state = evaluate_regulator(samples, trading_date=DAY, at=NOW, config=CONFIG)

        assert state.sample_30 is not None
        assert state.sample_30.expectancy_r < 0
        assert state.sample_30.confidence_high > 0
        assert state.state is RegulatorState.NORMAL

    def test_the_reason_never_states_a_conclusion_it_cannot_hold(self) -> None:
        """Un systeme qui coupe le risque apres cinq pertes est bruyant, pas prudent."""
        state = evaluate_regulator([D(-3)] * 5, trading_date=DAY, at=NOW, config=CONFIG)

        assert state.state is RegulatorState.NORMAL
        assert "5 trades sur 30" in state.reason


class TestBootstrapDeterminism:
    """§17.3 : « un regulateur qui n'est pas reproductible n'est pas auditable ».

    Deux appels de meme graine rendent le meme intervalle, des mois plus tard.
    """

    def test_the_same_seed_yields_the_same_interval(self) -> None:
        first = bootstrap_confidence_interval(
            MIXED_HISTORY, iterations=200, confidence=D("0.95"), seed=7
        )
        second = bootstrap_confidence_interval(
            MIXED_HISTORY, iterations=200, confidence=D("0.95"), seed=7
        )

        assert first == second

    def test_two_evaluations_of_the_same_history_agree(self) -> None:
        first = evaluate_regulator(MIXED_HISTORY, trading_date=DAY, at=NOW, config=CONFIG)
        second = evaluate_regulator(MIXED_HISTORY, trading_date=DAY, at=NOW, config=CONFIG)

        assert first.state is second.state
        assert first.sample_30 == second.sample_30
        assert first.sample_40 == second.sample_40

    def test_the_interval_brackets_the_sample_mean(self) -> None:
        interval = bootstrap_confidence_interval(
            MIXED_HISTORY, iterations=200, confidence=D("0.95"), seed=7
        )

        assert interval is not None
        low, high = interval
        assert low <= sum(MIXED_HISTORY, D(0)) / len(MIXED_HISTORY) <= high

    def test_an_empty_sample_has_no_interval_rather_than_a_zero(self) -> None:
        """Une borne calculee sur zero observation serait un chiffre sans referent."""
        empty: list[Decimal] = []

        assert (
            bootstrap_confidence_interval(empty, iterations=100, confidence=D("0.95"), seed=1)
            is None
        )

    def test_a_confidence_outside_the_unit_interval_is_refused(self) -> None:
        with pytest.raises(ValueError, match="niveau de confiance invalide"):
            bootstrap_confidence_interval([D(1)], iterations=10, confidence=D(1), seed=1)

    def test_a_bootstrap_without_resampling_is_refused(self) -> None:
        with pytest.raises(ValueError, match="bootstrap impossible"):
            bootstrap_confidence_interval([D(1)], iterations=0, confidence=D("0.95"), seed=1)


class TestSessionGatesEachControl:
    """§11.7 : les onze controles de session, un par un.

    « Une information absente refuse » : un tier de liquidite inconnu vaut
    refus, jamais « probablement tier 1 ».
    """

    def test_a_conforming_context_raises_no_session_reason(self) -> None:
        """Un tuple vide dit « aucun frein de session », pas « trade autorise »."""
        assert evaluate_session_gates(make_context()) == ()

    def test_a_phase_closed_to_entries_refuses(self) -> None:
        """Controle « phase » : a 14h30 Paris, le blackout US interdit d'entrer."""
        context = make_context(gate=make_gate(at=datetime(2026, 8, 3, 12, 30, tzinfo=UTC)))

        assert context.gate.phase is TradingPhase.US_NEWS_BLACKOUT
        assert evaluate_session_gates(context) == (NoTradeReason.WINDOW_CLOSED,)

    def test_a_pair_outside_its_own_window_refuses(self) -> None:
        """Controle « fenetre paire » : USD/CAD a 10h00 Paris, le dollar dort."""
        context = make_context(gate=make_gate(pair=Pair("USD_CAD")))

        assert context.gate.phase is TradingPhase.LONDON_PRIME
        assert evaluate_session_gates(context) == (NoTradeReason.WINDOW_CLOSED,)

    def test_a_scheduled_release_silences_the_pair(self) -> None:
        """Controle « blackout » : hard gate, « meme si le setup est parfait »."""
        event = ScheduledEvent(
            event_id="nfp-2026-08",
            currency="USD",
            category="US_TIER_1",
            tier="TIER_1",
            scheduled_at_utc=NOW + timedelta(minutes=10),
        )
        context = make_context(gate=make_gate(events=[event]))

        assert evaluate_session_gates(context) == (NoTradeReason.BLACKOUT,)

    def test_an_unknown_liquidity_tier_refuses_rather_than_guesses(self) -> None:
        """Controle « tier liquidite » : un refus coute une occasion, une
        hypothese coute une position."""
        assert evaluate_session_gates(make_context(liquidity_tier=None)) == (
            NoTradeReason.LIQUIDITY_TIER,
        )

    def test_the_third_liquidity_tier_is_excluded(self) -> None:
        """« Spreads et gaps incompatibles avec un risk engine serieux » (§6.12)."""
        assert evaluate_session_gates(make_context(liquidity_tier=LiquidityTier.TIER_3)) == (
            NoTradeReason.LIQUIDITY_TIER,
        )

    def test_an_entry_without_a_watchlist_reference_refuses(self) -> None:
        """Controle « watchlist » (ROUTINE-007) : le brief doit etre cite."""
        assert evaluate_session_gates(make_context(watchlist_entry_id=None)) == (
            NoTradeReason.NOT_IN_WATCHLIST,
        )

    def test_an_entry_without_a_conditional_plan_refuses(self) -> None:
        """Controle « plan conditionnel » : le scenario doit avoir ete ecrit avant."""
        assert evaluate_session_gates(make_context(conditional_plan_id=None)) == (
            NoTradeReason.NOT_IN_WATCHLIST,
        )

    def test_too_little_time_before_the_entry_lock_refuses(self) -> None:
        """Controle « temps avant entry lock » : il reste 11h30 a 10h00 Paris."""
        context = make_context(min_seconds_before_entry_lock=12 * 3600)

        assert context.gate.seconds_to_entry_lock == 11 * 3600 + 30 * 60
        assert evaluate_session_gates(context) == (NoTradeReason.WINDOW_CLOSED,)

    def test_too_little_time_before_the_flat_refuses(self) -> None:
        """Controle « temps avant flat » : un trade doit vivre dans sa fenetre."""
        context = make_context(min_seconds_before_flat=14 * 3600)

        assert context.gate.seconds_to_flat == 12 * 3600 + 45 * 60
        assert evaluate_session_gates(context) == (NoTradeReason.TIME_TO_FLAT_INSUFFICIENT,)

    def test_a_hard_background_veto_refuses(self) -> None:
        """Controle « biais de fond » : le veto HARD ferme la session."""
        assert evaluate_session_gates(make_context(background_veto=VetoStrength.HARD)) == (
            NoTradeReason.BACKGROUND_VETO,
        )

    def test_a_soft_background_veto_does_not_close_the_session(self) -> None:
        """Le SOFT plafonne le risque (§11.5) ; il n'interdit pas d'entrer."""
        assert evaluate_session_gates(make_context(background_veto=VetoStrength.SOFT)) == ()

    def test_an_incoherent_triangulation_refuses(self) -> None:
        """Controle « triangulation » : une croix est un produit de deux jambes."""
        assert evaluate_session_gates(
            make_context(triangulation=TriangulationVerdict.INCOHERENT)
        ) == (NoTradeReason.CROSS_INCOHERENT,)

    def test_a_mixed_triangulation_is_a_warning_not_a_refusal(self) -> None:
        """MIXED est un avertissement dont l'arbitrage appartient a Hermes."""
        assert evaluate_session_gates(make_context(triangulation=TriangulationVerdict.MIXED)) == ()

    def test_an_unknown_triangulation_does_not_refuse_a_dollar_pair(self) -> None:
        """UNKNOWN couvre les paires en USD, ou la triangulation n'a pas de sens."""
        assert (
            evaluate_session_gates(make_context(triangulation=TriangulationVerdict.UNKNOWN)) == ()
        )

    def test_a_stopped_regulator_refuses(self) -> None:
        """Controle « regulateur » : `STOPPED_REVIEW` verrouille la session."""
        assert evaluate_session_gates(make_context(regulator=RegulatorState.STOPPED_REVIEW)) == (
            NoTradeReason.RISK_LOCK,
        )

    def test_a_reduced_regulator_does_not_refuse(self) -> None:
        """REDUCED divise la taille, il ne ferme pas la porte."""
        assert evaluate_session_gates(make_context(regulator=RegulatorState.REDUCED)) == ()


class TestSessionGatesReportEverything:
    """§11.7 : « tous les motifs sont rendus, pas seulement le premier ».

    Savoir qu'un trade echoue sur la fenetre *et* sur le tier vaut mieux que
    de decouvrir le second refus au tir suivant.
    """

    def test_three_simultaneous_failures_are_all_reported(self) -> None:
        context = make_context(
            liquidity_tier=LiquidityTier.TIER_3,
            morning_brief_id=None,
            regulator=RegulatorState.STOPPED_REVIEW,
        )

        reasons = evaluate_session_gates(context)

        assert set(reasons) == {
            NoTradeReason.LIQUIDITY_TIER,
            NoTradeReason.NOT_IN_WATCHLIST,
            NoTradeReason.RISK_LOCK,
        }
        assert len(reasons) == 3

    def test_the_calendar_reasons_are_carried_over_untouched(self) -> None:
        """Le Risk Engine ne recalcule pas les horaires : il les reprend."""
        gate = make_gate(at=datetime(2026, 8, 3, 12, 30, tzinfo=UTC))
        context = make_context(gate=gate, liquidity_tier=None)

        reasons = evaluate_session_gates(context)

        assert set(gate.reasons).issubset(set(reasons))
        assert NoTradeReason.LIQUIDITY_TIER in reasons

    def test_the_same_reason_is_never_reported_twice(self) -> None:
        """A 08h30 Paris, la phase et la fenetre portent le meme code."""
        context = make_context(gate=make_gate(at=datetime(2026, 8, 3, 6, 30, tzinfo=UTC)))

        reasons = evaluate_session_gates(context)

        assert context.gate.phase is TradingPhase.LONDON_PREOPEN
        assert reasons == (NoTradeReason.WINDOW_CLOSED,)

    def test_every_reason_belongs_to_the_logged_catalogue(self) -> None:
        """Un motif hors catalogue serait invisible dans les statistiques de refus."""
        context = make_context(
            gate=make_gate(at=datetime(2026, 8, 3, 6, 30, tzinfo=UTC)),
            liquidity_tier=None,
            watchlist_entry_id=None,
            background_veto=VetoStrength.HARD,
            triangulation=TriangulationVerdict.INCOHERENT,
            regulator=RegulatorState.STOPPED_REVIEW,
            min_seconds_before_flat=14 * 3600,
        )

        reasons = evaluate_session_gates(context)

        assert all(reason in set(NoTradeReason) for reason in reasons)
        assert len(reasons) == len(set(reasons))


class TestWatchlistDiscipline:
    """§7.8 / ROUTINE-007 : « toute entree posterieure a 08h00 cite le brief ».

    Les trois identifiants — brief, entree de watchlist, plan conditionnel —
    sont obligatoires ensemble : deux sur trois ne prouvent rien.
    """

    def test_the_three_references_are_required_together(self) -> None:
        assert make_context().has_brief_context is True
        assert make_context(conditional_plan_id=None).has_brief_context is False
        assert make_context(morning_brief_id=None).has_brief_context is False
        assert make_context(watchlist_entry_id=None).has_brief_context is False

    def test_a_critical_asian_event_opens_the_night_without_a_brief(self) -> None:
        """Seule exception : le brief n'existe pas encore, il ne peut etre cite."""
        gate = make_gate(pair=ASIA_PAIR, at=ASIA_NOW)
        context = SessionGateContext(
            gate=gate,
            liquidity_tier=LiquidityTier.TIER_1,
            critical_asian_event=True,
            trading_day_status=TradingDayStatus.OPEN,
            is_a_plus_setup=True,
        )

        assert gate.phase is TradingPhase.ASIA_SENTINEL
        assert evaluate_session_gates(context) == ()

    def test_a_night_entry_without_the_event_is_out_of_discipline(self) -> None:
        """Sans evenement et sans contexte, ce n'est pas une exception."""
        context = SessionGateContext(
            gate=make_gate(pair=ASIA_PAIR, at=ASIA_NOW),
            liquidity_tier=LiquidityTier.TIER_1,
            trading_day_status=TradingDayStatus.OPEN,
            is_a_plus_setup=True,
        )

        assert evaluate_session_gates(context) == (NoTradeReason.NOT_IN_WATCHLIST,)

    def test_the_exception_does_not_survive_the_morning_brief(self) -> None:
        """A 10h00 Paris, le brief existe : l'evenement asiatique ne dispense plus."""
        context = SessionGateContext(
            gate=make_gate(),
            liquidity_tier=LiquidityTier.TIER_1,
            critical_asian_event=True,
            trading_day_status=TradingDayStatus.OPEN,
            is_a_plus_setup=True,
        )

        assert evaluate_session_gates(context) == (NoTradeReason.NOT_IN_WATCHLIST,)

    def test_a_fully_documented_night_entry_needs_no_exception(self) -> None:
        gate = make_gate(pair=ASIA_PAIR, at=ASIA_NOW)
        context = make_context(gate=gate)

        assert evaluate_session_gates(context) == ()


class TestFlatCompliance:
    """§11.8, RISK-040 : « a 23h00 : open_positions == 0. Sinon FLAT_VIOLATION ».

    Le controle ne juge pas la cause : une position heritee d'un incident
    technique produit la meme violation, et c'est voulu.

    `check_flat_compliance` est la **seule** implementation de la regle. Elle
    l'a longtemps partagee avec deux copies en ligne — au demarrage et au
    reset — qui divergeaient sur le seuil, l'ancrage et la source du comptage.
    """

    #: 23h00 Paris le 3 aout 2026 (ete) : l'instant exact du reset.
    RESET = datetime(2026, 8, 3, 21, 0, tzinfo=UTC)
    #: 22h50 Paris : apres le flat obligatoire (22h45), avant le reset (23h00).
    BETWEEN_FLAT_AND_RESET = datetime(2026, 8, 3, 20, 50, tzinfo=UTC)

    @staticmethod
    def _check(at: datetime, *, positions: int, day: date = DAY) -> str | None:
        return check_flat_compliance(
            at=at, trading_date=day, open_positions=positions, calendar=CONFIG.calendar
        )

    def test_a_position_surviving_the_reset_is_a_violation(self) -> None:
        assert self._check(self.RESET, positions=1) == FLAT_VIOLATION

    def test_an_empty_inventory_at_the_reset_is_clean(self) -> None:
        assert self._check(self.RESET, positions=0) is None

    def test_an_open_position_during_the_day_is_not_a_violation(self) -> None:
        """A 10h00 du matin, une position ouverte est le fonctionnement normal."""
        assert self._check(NOW, positions=1) is None

    def test_the_threshold_is_the_flat_deadline_not_the_end_of_the_day(self) -> None:
        """Quinze minutes d'angle mort, entre 22h45 et 23h00 heure de Paris.

        Le controle s'appuyait sur la borne de fin de la journee logique
        (23h00) alors que le flat obligatoire tombe a 22h45. Une position
        ouverte a 22h50 violait donc le flat tout en passant le controle — et
        elle le passait au moment precis ou l'on se preparait a fermer la
        journee.
        """
        assert self._check(self.BETWEEN_FLAT_AND_RESET, positions=1) == FLAT_VIOLATION

    def test_the_check_anchors_on_the_day_it_is_given(self) -> None:
        """A l'instant du reset, `at` appartient deja a la journee suivante.

        Verifier l'echeance de *cette* journee-la la placerait vingt-trois
        heures dans le futur : le controle repondrait « journee en cours » et
        la violation passerait inapercue. D'ou la journee demandee en
        parametre — aucun defaut n'est correct pour les deux appelants.
        """
        assert business_date_for(self.RESET, config=CONFIG) == date(2026, 8, 4)

        assert self._check(self.RESET, positions=1, day=DAY) == FLAT_VIOLATION
        assert self._check(self.RESET, positions=1, day=date(2026, 8, 4)) is None

    def test_a_violation_is_still_reported_long_after_the_deadline(self) -> None:
        late = self.RESET + timedelta(hours=6)

        assert self._check(late, positions=1) == FLAT_VIOLATION


class TestLogicalTradingDay:
    """RISK-045 : « tous les compteurs utilisent la journee du calendrier ».

    C'est le test qui prouve que la regle est appliquee : deux trades separes
    de vingt minutes, la meme date UTC, et pourtant deux journees.
    """

    #: 22h50 Paris — dernier souffle de la journee du 3 aout.
    BEFORE_RESET = datetime(2026, 8, 3, 20, 50, tzinfo=UTC)
    #: 23h10 Paris — le meme jour UTC, mais la journee du 4 aout a commence.
    AFTER_RESET = datetime(2026, 8, 3, 21, 10, tzinfo=UTC)

    def test_two_instants_twenty_minutes_apart_belong_to_two_days(self) -> None:
        assert self.BEFORE_RESET.date() == self.AFTER_RESET.date()
        assert business_date_for(self.BEFORE_RESET, config=CONFIG) == date(2026, 8, 3)
        assert business_date_for(self.AFTER_RESET, config=CONFIG) == date(2026, 8, 4)

    def test_two_trades_across_the_reset_do_not_share_a_counter(self) -> None:
        """Un compteur ancre sur la date UTC les aurait fusionnes en un seul jour."""
        first_day = start_business_day(
            None,
            business_date=business_date_for(self.BEFORE_RESET, config=CONFIG),
            equity=EQUITY,
            config=CONFIG,
        )
        first_day = register_order_placed(
            first_day, order_id="tard", risk_pct=D("1.0"), config=CONFIG, at=self.BEFORE_RESET
        )

        second_day = start_business_day(
            first_day,
            business_date=business_date_for(self.AFTER_RESET, config=CONFIG),
            equity=EQUITY,
            config=CONFIG,
        )
        second_day = register_order_placed(
            second_day, order_id="tot", risk_pct=D("1.0"), config=CONFIG, at=self.AFTER_RESET
        )

        assert first_day.new_trades_today == 1
        assert second_day.new_trades_today == 1
        assert second_day.business_date == date(2026, 8, 4)

    def test_the_budget_of_the_previous_day_does_not_cross_the_reset(self) -> None:
        """Le risque des positions heritees releve du portefeuille (sheet §27)."""
        first_day = register_order_placed(
            fresh_state(), order_id="tard", risk_pct=D("1.0"), config=CONFIG, at=self.BEFORE_RESET
        )

        second_day = start_business_day(
            first_day,
            business_date=business_date_for(self.AFTER_RESET, config=CONFIG),
            equity=EQUITY,
            config=CONFIG,
        )

        assert first_day.daily_risk_reserved == Money.of(D(1000), "EUR")
        assert second_day.daily_risk_reserved == Money.of(D(0), "EUR")

    def test_the_reset_instant_follows_daylight_saving(self) -> None:
        """23h00 Paris vaut 21:00 UTC en ete et 22:00 UTC en hiver."""
        summer = datetime(2026, 8, 3, 21, 0, tzinfo=UTC)
        winter = datetime(2026, 1, 15, 21, 0, tzinfo=UTC)

        assert business_date_for(summer, config=CONFIG) == date(2026, 8, 4)
        assert business_date_for(winter, config=CONFIG) == date(2026, 1, 15)
        assert business_date_for(winter + timedelta(hours=1), config=CONFIG) == date(2026, 1, 16)

    def test_the_session_gate_reads_friday_on_the_logical_day(self) -> None:
        """Vendredi 23h10 Paris est deja samedi : le regime hebdo a bascule."""
        friday = make_context(gate=make_gate(at=datetime(2026, 8, 7, 8, 0, tzinfo=UTC)))
        monday = make_context()

        assert friday.is_friday is True
        assert monday.is_friday is False


@pytest.mark.parametrize(
    "control",
    [
        "phase",
        "fenetre paire",
        "blackout",
        "tier liquidite",
        "watchlist",
        "plan conditionnel",
        "temps avant entry lock",
        "temps avant flat",
        "biais de fond",
        "triangulation",
        "regulateur",
    ],
)
def test_every_control_of_section_11_7_has_an_isolated_test(control: str) -> None:
    """Garde-fou : les onze controles enumeres par §11.7 sont couverts, nommement."""
    import inspect

    source = inspect.getsource(
        inspect.getmodule(test_every_control_of_section_11_7_has_an_isolated_test)
    )

    assert f"« {control} »" in source


def test_no_layer_of_the_enrichment_reads_a_wall_clock() -> None:
    """Invariant 3 : tout instant est injecte, jamais lu sur l'horloge locale."""
    import inspect

    from engines.risk import gates, multipliers, regulator, state

    for module in (gates, multipliers, regulator, state):
        source = inspect.getsource(module)

        assert "utcnow()" not in source
        assert "datetime.now(" not in source
        assert "utc_now()" not in source


def test_the_regulator_only_produces_a_multiplier() -> None:
    """§17.7 : « le risque peut etre reduit sans modifier la strategie »."""
    import inspect

    from engines.risk import regulator

    source = inspect.getsource(regulator)

    assert "strategy_version" not in source
    assert "TradeProposal" not in source


def test_the_signing_path_accepts_no_field_that_could_loosen_a_gate() -> None:
    """Le seul emetteur du jeton signe n'accepte pas de contexte de session.

    Ce test a d'abord servi a constater l'inverse : `RiskService.evaluate`
    n'avait aucun parametre pour recevoir les controles, qui valaient donc
    toujours `None` sur la chaine qui autorise reellement une execution. La
    correction aurait pu s'arreter a « ajouter un parametre » — elle serait
    alors passee a cote du probleme suivant, plus grave : un appelant capable
    de fournir un `SessionGateContext` complet peut y ecrire
    `watchlist_entry_id`, `liquidity_tier` ou `is_a_plus_setup`, c'est-a-dire
    se delivrer lui-meme les autorisations que le controle etait cense
    verifier.

    D'ou la forme finale : la methode n'accepte que des `AnalysisFacts`, quatre
    champs qui ne peuvent qu'**ajouter** un refus. Le reste est relu en base ou
    recalcule. Ce test verifie la porte, pas le mur : si `session_context`
    revient un jour dans cette signature, l'auto-autorisation revient avec.
    """
    import inspect

    from engines.risk import AnalysisFacts
    from infrastructure.risk import RiskService

    parameters = inspect.signature(RiskService.evaluate).parameters

    assert "session_context" not in parameters
    assert parameters["analysis"].annotation == AnalysisFacts | None

    loosening = {"gate", "watchlist_entry_id", "conditional_plan_id", "liquidity_tier"}
    loosening |= {"is_a_plus_setup", "trading_day_status", "morning_brief_id", "regulator"}
    assert loosening.isdisjoint(AnalysisFacts.model_fields)
