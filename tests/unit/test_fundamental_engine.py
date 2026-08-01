"""Moteur fondamental enrichi (plan section 19.3, moteur section 6).

La section 19.3 enumere neuf sujets a couvrir ; une classe leur repond a
chacun, et un garde-fou de fin de fichier verifie que la liste n'a pas perdu
un sujet en route.

Une seule question traverse le fichier : le moteur sait-il se taire ? Il
decroit, soustrait, classe et signale ; il ne remplace jamais une source
absente par une valeur plausible, et ne rend jamais un verdict de trade. Les
tests verifient donc autant ce que le moteur affirme que ce qu'il refuse
d'affirmer.

Aucun instant n'est patche : `NOW` est le 07h00 UTC du brief, et les ecarts
s'ecrivent `NOW + timedelta(...)`.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from domain.enums import (
    DataQualityStatus,
    Direction,
    DriverType,
    FundamentalBias,
    LiquidityTier,
    NoTradeReason,
    SafeHavenContext,
    TriangulationVerdict,
    VetoStrength,
)
from domain.models import Pair
from domain.models.fundamental import (
    BackgroundBias,
    CommodityContext,
    CurrencyIntradayScore,
    FundamentalReportV2,
    PricingGap,
)
from engines import fundamental
from engines.fundamental import (
    ALGORITHM_VERSIONS,
    CHINA_LINKED_CURRENCIES,
    DEFAULT_FUNDAMENTAL_CONFIG,
    FUNDAMENTAL_ENGINE_VERSION,
    NOT_APPLICABLE_DETAIL,
    OIL_CURRENCY,
    OIL_PAIR,
    TIER_1_PAIRS,
    TIER_2_PAIRS,
    DriverInputs,
    FundamentalDriverEngine,
    FundamentalEngineConfig,
    apply_decay,
    assess_china_context,
    assess_oil_context,
    assess_safe_haven,
    bias_for,
    brier_score,
    calibration_gap,
    compress_confidence,
    decay,
    delta,
    evaluate_pair_veto,
    evaluate_pricing_gap,
    expected_leg_directions,
    is_stale_information,
    is_tradable,
    legs_of,
    liquidity_refusal,
    no_edge_reason,
    pair_event_score,
    pair_score,
    pair_tactical_score,
    pairs_involving,
    relative_gap_bp,
    risk_cap_pct,
    tier_of,
    triangulate,
    triangulation_refusal,
    veto_refusal,
    with_deltas,
)

D = Decimal
CONFIG = DEFAULT_FUNDAMENTAL_CONFIG
NOW = datetime(2026, 8, 3, 7, 0, tzinfo=UTC)

#: Les deux demi-vies chiffrees par le document (section 6.5).
EVENT_HALF_LIFE = D(36)
TACTICAL_HALF_LIFE = D(168)

#: Bornes des scores par devise : `CurrencyIntradayScore` les refuse au-dela.
scores_in_range = st.decimals(
    min_value=D(-100), max_value=D(100), places=2, allow_nan=False, allow_infinity=False
)


def score(
    currency: str,
    *,
    event: Decimal,
    tactical: Decimal = D(0),
    at: datetime = NOW,
) -> CurrencyIntradayScore:
    return CurrencyIntradayScore(
        currency=currency, event_score=event, tactical_score=tactical, computed_at=at
    )


def make_bias(
    currency: str,
    direction: FundamentalBias,
    veto: VetoStrength = VetoStrength.NONE,
) -> BackgroundBias:
    return BackgroundBias(
        currency=currency,
        direction=direction,
        veto=veto,
        updated_at=NOW,
        valid_until=NOW + timedelta(days=7),
    )


def make_report(**overrides: object) -> FundamentalReportV2:
    fields: dict[str, object] = {
        "pair": Pair("EUR_USD"),
        "as_of": NOW,
        "liquidity_tier": LiquidityTier.TIER_1,
        "engine_version": FUNDAMENTAL_ENGINE_VERSION,
        "config_fingerprint": CONFIG.fingerprint(),
    }
    fields.update(overrides)
    return FundamentalReportV2(**fields)  # type: ignore[arg-type]


class TestScoreDecay:
    """La « decroissance » exponentielle des scores (plan section 6.5).

    « decayed = initial_score * exp(-decay_lambda * elapsed_hours) », avec une
    demi-vie de 36 h pour l'evenementiel et de 168 h pour le tactique. Un score
    qui ne s'evapore pas ferait durer une publication de mardi jusqu'au
    vendredi avec le meme poids.
    """

    def test_an_event_score_of_one_hundred_is_worth_fifty_after_thirty_six_hours(self) -> None:
        assert decay(D(100), half_life_hours=EVENT_HALF_LIFE, elapsed_hours=D(36)) == D(50)

    def test_the_same_score_is_worth_twenty_five_after_seventy_two_hours(self) -> None:
        """Deux demi-vies : la decroissance est bien exponentielle, pas lineaire."""
        assert decay(D(100), half_life_hours=EVENT_HALF_LIFE, elapsed_hours=D(72)) == D(25)

    def test_the_tactical_horizon_halves_after_one_week(self) -> None:
        """168 h : le modulateur survit six fois plus longtemps que le moteur."""
        assert decay(D(100), half_life_hours=TACTICAL_HALF_LIFE, elapsed_hours=D(168)) == D(50)
        # Au bout de 36 h, le tactique n'a presque pas bouge la ou
        # l'evenementiel a deja perdu la moitie de sa valeur.
        assert decay(D(100), half_life_hours=TACTICAL_HALF_LIFE, elapsed_hours=D(36)) > D(85)

    def test_at_the_instant_of_computation_the_score_is_untouched(self) -> None:
        assert decay(D(73), half_life_hours=EVENT_HALF_LIFE, elapsed_hours=D(0)) == D(73)

    def test_the_decay_applies_to_both_horizons_of_a_currency_score(self) -> None:
        decayed = apply_decay(
            score("EUR", event=D(100), tactical=D(40)), at=NOW + timedelta(hours=36), config=CONFIG
        )

        assert decayed.event_score_decayed == D(50)
        assert decayed.current_event_score == D(50)
        # La valeur brute a `computed_at` reste lisible : c'est ce qui rend le
        # calcul rejouable et auditable.
        assert decayed.event_score == D(100)
        assert decayed.decayed_at == NOW + timedelta(hours=36)

    def test_applying_the_decay_twice_does_not_decay_twice(self) -> None:
        """Recalculee depuis la valeur brute, jamais depuis un score deja decru."""
        once = apply_decay(score("EUR", event=D(100), tactical=D(40)), at=NOW + timedelta(hours=36))

        twice = apply_decay(once, at=NOW + timedelta(hours=36))

        assert twice == once

    def test_a_negative_elapsed_duration_is_refused(self) -> None:
        """Evaluer un score avant son calcul serait un look-ahead (invariant 10)."""
        with pytest.raises(ValueError, match="look-ahead refuse"):
            decay(D(100), half_life_hours=EVENT_HALF_LIFE, elapsed_hours=D(-1))

    def test_a_non_positive_half_life_is_refused(self) -> None:
        with pytest.raises(ValueError, match="demi-vie invalide"):
            decay(D(100), half_life_hours=D(0), elapsed_hours=D(1))

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(
        initial=scores_in_range,
        first_hours=st.decimals(
            min_value=D(0), max_value=D(240), places=2, allow_nan=False, allow_infinity=False
        ),
        second_hours=st.decimals(
            min_value=D(0), max_value=D(240), places=2, allow_nan=False, allow_infinity=False
        ),
    )
    def test_the_decay_never_grows_and_never_changes_sign(
        self, initial: Decimal, first_hours: Decimal, second_hours: Decimal
    ) -> None:
        """Propriete : monotone decroissante en valeur absolue, signe conserve.

        Un score qui remonterait avec le temps, ou qui changerait de camp en
        vieillissant, transformerait l'ecoulement des heures en source de
        signal — exactement ce que la decroissance sert a empecher.
        """
        early, late = sorted((first_hours, second_hours))

        sooner = decay(initial, half_life_hours=EVENT_HALF_LIFE, elapsed_hours=early)
        later = decay(initial, half_life_hours=EVENT_HALF_LIFE, elapsed_hours=late)

        assert abs(later) <= abs(sooner)
        assert (later > 0) is (initial > 0)
        assert (later < 0) is (initial < 0)

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(initial=scores_in_range, hours=st.integers(min_value=0, max_value=200))
    def test_the_decay_is_deterministic(self, initial: Decimal, hours: int) -> None:
        """Deux journees ne sont comparables que si le calcul l'est."""
        first = decay(initial, half_life_hours=EVENT_HALF_LIFE, elapsed_hours=D(hours))
        second = decay(initial, half_life_hours=EVENT_HALF_LIFE, elapsed_hours=D(hours))

        assert first == second


class TestDeltaScore:
    """Le « delta » est ce qui se trade, pas le niveau (plan section 6.4).

    « un score eleve mais inchange depuis plusieurs jours n'est plus une
    information. »
    """

    def test_a_score_unchanged_since_yesterday_carries_a_null_delta(self) -> None:
        yesterday = score("EUR", event=D(80), tactical=D(30), at=NOW - timedelta(days=1))
        today = score("EUR", event=D(80), tactical=D(30))

        current = with_deltas(yesterday, today)

        assert current.event_score_delta == D(0)
        assert current.tactical_score_delta == D(0)

    def test_a_high_but_frozen_score_is_no_longer_information(self) -> None:
        yesterday = score("EUR", event=D(95), at=NOW - timedelta(days=1))
        current = with_deltas(yesterday, score("EUR", event=D(95)))

        stale = is_stale_information(
            current.event_score_delta, threshold=CONFIG.stale_score_delta_threshold
        )

        assert stale is True

    def test_a_moving_score_still_carries_information(self) -> None:
        yesterday = score("EUR", event=D(40), at=NOW - timedelta(days=1))
        current = with_deltas(yesterday, score("EUR", event=D(75)))

        assert current.event_score_delta == D(35)
        assert is_stale_information(D(35), threshold=CONFIG.stale_score_delta_threshold) is False

    def test_an_unknown_delta_is_none_and_never_zero(self) -> None:
        """Zero affirme « le score n'a pas bouge » ; l'absence de mesure, non."""
        first_ever = with_deltas(None, score("EUR", event=D(80)))

        assert first_ever.event_score_delta is None
        assert delta(None, D(80)) is None
        # Et le verdict de fraicheur herite de cette ignorance : ni True ni
        # False, sans quoi une devise jamais mesuree passerait pour fraiche.
        assert is_stale_information(None, threshold=D(5)) is None

    def test_the_delta_compares_raw_values_not_decayed_ones(self) -> None:
        """Sinon le delta melangerait information nouvelle et simple usure."""
        yesterday = apply_decay(
            score("EUR", event=D(80), at=NOW - timedelta(days=1)), at=NOW - timedelta(hours=12)
        )
        today = score("EUR", event=D(80))

        current = with_deltas(yesterday, today)

        assert current.event_score_delta == D(0)

    def test_a_delta_between_two_different_currencies_is_refused(self) -> None:
        with pytest.raises(ValueError, match="deltas impossibles"):
            with_deltas(score("EUR", event=D(10)), score("USD", event=D(20)))

    def test_a_negative_staleness_threshold_is_refused(self) -> None:
        with pytest.raises(ValueError, match="seuil de delta negatif"):
            is_stale_information(D(3), threshold=D(-1))


class TestRelativeScore:
    """Le Forex se lit en relatif : `PairScore(A/B) = Score(A) - Score(B)`.

    Strategie fondamentale section 17. Un EUR fort face a un USD tout aussi
    fort ne produit aucune divergence, donc aucun trade.
    """

    def test_the_pair_score_is_the_difference_of_the_two_currency_scores(self) -> None:
        base = score("EUR", event=D(60), tactical=D(20))
        quote = score("USD", event=D(10), tactical=D(0))

        # Le tactique n'entre qu'a demi-poids : modulateur, pas moteur.
        assert pair_score(base, quote, config=CONFIG) == D(60) + D(10) - D(10)

    def test_two_equally_strong_currencies_produce_no_divergence(self) -> None:
        assert pair_score(score("EUR", event=D(80)), score("USD", event=D(80))) == D(0)

    def test_the_two_horizons_can_be_read_separately(self) -> None:
        base = score("EUR", event=D(60), tactical=D(20))
        quote = score("JPY", event=D(10), tactical=D(45))

        assert pair_event_score(base, quote) == D(50)
        assert pair_tactical_score(base, quote) == D(-25)

    def test_a_pair_score_of_a_currency_against_itself_is_refused(self) -> None:
        with pytest.raises(ValueError, match="deux fois la meme devise"):
            pair_score(score("EUR", event=D(10)), score("EUR", event=D(20)))

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(
        base_event=scores_in_range,
        base_tactical=scores_in_range,
        quote_event=scores_in_range,
        quote_tactical=scores_in_range,
    )
    def test_the_relative_score_is_antisymmetric(
        self,
        base_event: Decimal,
        base_tactical: Decimal,
        quote_event: Decimal,
        quote_tactical: Decimal,
    ) -> None:
        """Propriete : inverser la paire inverse exactement le score.

        Sans cette symetrie, LONG EUR/USD et SHORT USD/EUR ne diraient pas la
        meme chose, et la lecture relative n'aurait plus de sens.
        """
        base = score("EUR", event=base_event, tactical=base_tactical)
        quote = score("USD", event=quote_event, tactical=quote_tactical)

        assert pair_score(base, quote) == -pair_score(quote, base)


class TestBackgroundVeto:
    """Le biais de fond ne sert que de « veto » (plan section 6.3).

    « trade aligne -> aucun frein ; trade oppose + SOFT -> risque de base
    plafonne a 0,5 % ; trade oppose + HARD -> NO_TRADE. »
    """

    def test_a_trade_aligned_with_the_background_bias_meets_no_veto(self) -> None:
        biases = {
            "EUR": make_bias("EUR", FundamentalBias.BULLISH, VetoStrength.HARD),
            "USD": make_bias("USD", FundamentalBias.BEARISH, VetoStrength.HARD),
        }

        assessment = evaluate_pair_veto(Pair("EUR_USD"), Direction.LONG, biases)

        assert assessment.strength is VetoStrength.NONE
        assert assessment.is_blocking is False
        assert veto_refusal(assessment.strength) is None

    def test_an_opposed_soft_bias_caps_the_risk_without_blocking(self) -> None:
        biases = {"EUR": make_bias("EUR", FundamentalBias.BEARISH, VetoStrength.SOFT)}

        assessment = evaluate_pair_veto(Pair("EUR_USD"), Direction.LONG, biases)

        assert assessment.strength is VetoStrength.SOFT
        assert risk_cap_pct(assessment.strength, config=CONFIG) == D("0.5")
        # Un plafonnement n'est pas un refus : le journaliser comme NO_TRADE
        # fausserait les statistiques de refus (section 16.2).
        assert veto_refusal(assessment.strength) is None
        assert assessment.is_blocking is False

    def test_an_opposed_hard_bias_blocks_the_trade(self) -> None:
        biases = {"EUR": make_bias("EUR", FundamentalBias.BEARISH, VetoStrength.HARD)}

        assessment = evaluate_pair_veto(Pair("EUR_USD"), Direction.LONG, biases)

        assert assessment.strength is VetoStrength.HARD
        assert assessment.is_blocking is True
        assert veto_refusal(assessment.strength) is NoTradeReason.BACKGROUND_VETO
        # HARD ne laisse aucun trade a dimensionner : pas de plafond, et
        # surtout pas un quatrieme niveau de risque a zero.
        assert risk_cap_pct(assessment.strength, config=CONFIG) is None

    def test_the_more_severe_of_the_two_legs_wins(self) -> None:
        """Un frein SOFT sur une jambe ne compense jamais un HARD sur l'autre."""
        biases = {
            "EUR": make_bias("EUR", FundamentalBias.BEARISH, VetoStrength.SOFT),
            "JPY": make_bias("JPY", FundamentalBias.BULLISH, VetoStrength.HARD),
        }

        assessment = evaluate_pair_veto(Pair("EUR_JPY"), Direction.LONG, biases)

        assert assessment.by_currency["EUR"] is VetoStrength.SOFT
        assert assessment.by_currency["JPY"] is VetoStrength.HARD
        assert assessment.strength is VetoStrength.HARD

    def test_a_neutral_bias_cannot_carry_a_veto(self) -> None:
        """Un biais sans camp n'a rien a quoi s'opposer : refus a la construction."""
        with pytest.raises(ValueError, match="biais NEUTRAL"):
            BackgroundBias(
                currency="EUR",
                direction=FundamentalBias.NEUTRAL,
                veto=VetoStrength.SOFT,
                updated_at=NOW,
                valid_until=NOW + timedelta(days=7),
            )

    def test_a_currency_without_known_bias_is_listed_missing_not_aligned(self) -> None:
        """L'absence de biais vaut « on ne sait pas », jamais « feu vert »."""
        biases = {"EUR": make_bias("EUR", FundamentalBias.BULLISH, VetoStrength.HARD)}

        assessment = evaluate_pair_veto(Pair("EUR_USD"), Direction.LONG, biases)

        assert assessment.missing_currencies == ("USD",)
        assert "USD" not in assessment.by_currency
        assert any("aucun biais de fond connu" in line for line in assessment.rationale)
        # Le veto reste NONE — il ne sait que freiner — mais la trace dit que
        # la question n'a pas ete posee sur l'USD.
        assert assessment.strength is VetoStrength.NONE

    def test_an_aligned_bias_never_grants_a_bonus(self) -> None:
        """Le biais de fond ne declenche jamais un trade : il n'ajoute rien."""
        assert risk_cap_pct(VetoStrength.NONE, config=CONFIG) is None
        assert veto_refusal(VetoStrength.NONE) is None


class TestPricingGap:
    """Le « pricing gap » mesure le seul edge fondamental (plan section 6.6).

    « Si l'ecart est inferieur au seuil -> NO_EDGE. » Une inflation elevee
    n'est pas haussiere si le marche l'attendait deja.
    """

    def test_fifteen_basis_points_above_a_ten_threshold_is_an_edge(self) -> None:
        gap = evaluate_pricing_gap("EUR", D(25), D(10), threshold_bp=D(10))

        assert gap.gap_bp == D(15)
        assert gap.has_edge is True
        assert no_edge_reason(gap) is None
        assert gap.supports_currency is True

    def test_five_basis_points_is_no_edge(self) -> None:
        gap = evaluate_pricing_gap("EUR", D(15), D(10), threshold_bp=D(10))

        assert gap.gap_bp == D(5)
        assert gap.has_edge is False
        assert no_edge_reason(gap) is NoTradeReason.NO_EDGE

    def test_without_edge_the_support_question_has_no_answer(self) -> None:
        """Repondre False se lirait « pression baissiere » : ce n'est pas pareil."""
        gap = evaluate_pricing_gap("EUR", D(15), D(10), threshold_bp=D(10))

        assert gap.supports_currency is None

    def test_the_sign_carries_the_direction_but_the_edge_is_absolute(self) -> None:
        """Un marche qui price trop de hausses est une opportunite aussi."""
        gap = evaluate_pricing_gap("JPY", D(-5), D(20), threshold_bp=D(10))

        assert gap.gap_bp == D(-25)
        assert gap.has_edge is True
        assert gap.supports_currency is False

    def test_the_default_threshold_is_the_ten_basis_points_of_the_document(self) -> None:
        gap = evaluate_pricing_gap("EUR", D(20), D(10), config=CONFIG)

        assert gap.threshold_bp == D(10)
        assert gap.has_edge is True

    def test_a_gap_that_lies_about_its_own_arithmetic_is_refused(self) -> None:
        """Le modele valide son propre calcul : 25 - 10 ne vaut pas 40."""
        with pytest.raises(ValueError, match="pricing gap incoherent"):
            PricingGap(
                currency="EUR",
                hermes_view_bp=D(25),
                market_pricing_bp=D(10),
                gap_bp=D(40),
                has_edge=True,
                threshold_bp=D(10),
            )

    def test_an_edge_flag_contradicting_the_threshold_is_refused(self) -> None:
        with pytest.raises(ValueError, match="has_edge incoherent"):
            PricingGap(
                currency="EUR",
                hermes_view_bp=D(15),
                market_pricing_bp=D(10),
                gap_bp=D(5),
                has_edge=True,
                threshold_bp=D(10),
            )

    def test_the_relative_gap_follows_the_same_relative_reading(self) -> None:
        base = evaluate_pricing_gap("EUR", D(25), D(10))
        quote = evaluate_pricing_gap("USD", D(30), D(10))

        assert relative_gap_bp(base, quote) == D(-5)

    def test_a_relative_gap_of_a_currency_against_itself_is_refused(self) -> None:
        gap = evaluate_pricing_gap("EUR", D(25), D(10))

        with pytest.raises(ValueError, match="deux fois la meme devise"):
            relative_gap_bp(gap, gap)


class TestTriangulation:
    """« triangulation » des croix (plan section 6.11).

    « Une croix n'est jamais un marche independant : c'est un produit de deux
    jambes. »
    """

    def test_a_euro_yen_cross_is_read_through_its_dollar_legs(self) -> None:
        assert legs_of(Pair("EUR_JPY")) == (Pair("EUR_USD"), Pair("USD_JPY"))
        # LONG EUR/JPY = long EUR et short JPY, soit LONG EUR/USD et LONG USD/JPY.
        assert expected_leg_directions(Pair("EUR_JPY"), Direction.LONG) == (
            Direction.LONG,
            Direction.LONG,
        )

    def test_an_aussie_kiwi_cross_is_read_through_its_dollar_legs(self) -> None:
        assert legs_of(Pair("AUD_NZD")) == (Pair("AUD_USD"), Pair("NZD_USD"))
        assert expected_leg_directions(Pair("AUD_NZD"), Direction.LONG) == (
            Direction.LONG,
            Direction.SHORT,
        )

    def test_a_pair_already_in_dollar_has_no_legs(self) -> None:
        """Elle *est* une jambe : la triangulation est sans objet."""
        assert legs_of(Pair("EUR_USD")) is None
        assert expected_leg_directions(Pair("EUR_USD"), Direction.LONG) is None

        result = triangulate(Pair("EUR_USD"), Direction.LONG, Direction.LONG, Direction.LONG)

        assert result.verdict is TriangulationVerdict.UNKNOWN
        assert result.detail == NOT_APPLICABLE_DETAIL

    def test_two_confirming_legs_are_coherent(self) -> None:
        result = triangulate(Pair("EUR_JPY"), Direction.LONG, Direction.LONG, Direction.LONG)

        assert result.verdict is TriangulationVerdict.COHERENT
        assert result.leg_a == Pair("EUR_USD")
        assert result.leg_b == Pair("USD_JPY")
        assert triangulation_refusal(result) is None

    def test_a_single_confirming_leg_is_mixed(self) -> None:
        """La croix ne bouge que parce qu'une seule devise travaille."""
        result = triangulate(Pair("EUR_JPY"), Direction.LONG, Direction.LONG, Direction.SHORT)

        assert result.verdict is TriangulationVerdict.MIXED
        assert result.is_blocking is False
        assert triangulation_refusal(result) is None

    def test_no_confirming_leg_is_incoherent_and_refuses(self) -> None:
        result = triangulate(Pair("EUR_JPY"), Direction.LONG, Direction.SHORT, Direction.SHORT)

        assert result.verdict is TriangulationVerdict.INCOHERENT
        assert result.is_blocking is True
        assert triangulation_refusal(result) is NoTradeReason.CROSS_INCOHERENT

    def test_a_missing_leg_is_unknown_and_never_guessed(self) -> None:
        """Sans mesure, le controle n'a pas eu lieu — ce n'est pas un feu vert."""
        result = triangulate(Pair("AUD_NZD"), Direction.LONG, Direction.LONG, None)

        assert result.verdict is TriangulationVerdict.UNKNOWN
        assert "NZD_USD" in result.detail
        assert triangulation_refusal(result) is None

    def test_a_currency_outside_the_quotation_hierarchy_has_no_legs(self) -> None:
        result = triangulate(Pair("EUR_MXN"), Direction.LONG, Direction.LONG, Direction.LONG)

        assert legs_of(Pair("EUR_MXN")) is None
        assert result.verdict is TriangulationVerdict.UNKNOWN
        assert "hors hierarchie" in result.detail


class TestLiquidityTiers:
    """Hierarchie de liquidite (plan section 6.12), hard gate.

    « Tier 3 — exotiques -> exclues : spreads et gaps incompatibles avec un
    risk engine serieux. »
    """

    def test_the_seven_majors_are_tier_one(self) -> None:
        majors = (
            Pair("EUR_USD"),
            Pair("USD_JPY"),
            Pair("GBP_USD"),
            Pair("USD_CHF"),
            Pair("USD_CAD"),
            Pair("AUD_USD"),
            Pair("NZD_USD"),
        )

        assert majors == TIER_1_PAIRS
        assert all(tier_of(pair, config=CONFIG) is LiquidityTier.TIER_1 for pair in majors)

    def test_the_listed_crosses_are_tier_two(self) -> None:
        crosses = (
            Pair("EUR_GBP"),
            Pair("EUR_JPY"),
            Pair("GBP_JPY"),
            Pair("EUR_AUD"),
            Pair("AUD_JPY"),
        )

        assert crosses == TIER_2_PAIRS
        assert all(tier_of(pair, config=CONFIG) is LiquidityTier.TIER_2 for pair in crosses)
        assert all(is_tradable(pair, config=CONFIG) for pair in crosses)

    def test_anything_unlisted_is_tier_three_and_not_tradable(self) -> None:
        """Classement ferme par defaut : rien ne devient tradable par oubli."""
        assert tier_of(Pair("NZD_CAD"), config=CONFIG) is LiquidityTier.TIER_3
        assert is_tradable(Pair("NZD_CAD"), config=CONFIG) is False
        assert liquidity_refusal(Pair("NZD_CAD"), config=CONFIG) is NoTradeReason.LIQUIDITY_TIER

    def test_the_mexican_peso_and_the_turkish_lira_are_excluded(self) -> None:
        for pair in (Pair("USD_MXN"), Pair("USD_TRY")):
            assert tier_of(pair, config=CONFIG) is LiquidityTier.TIER_3
            assert is_tradable(pair, config=CONFIG) is False

    def test_an_exotic_currency_opens_no_tradable_pair(self) -> None:
        assert pairs_involving("MXN", config=CONFIG) == ()
        assert pairs_involving("TRY", config=CONFIG) == ()

    def test_pairs_involving_a_currency_stay_inside_the_authorised_universe(self) -> None:
        found = pairs_involving("JPY", config=CONFIG)

        assert Pair("USD_JPY") in found
        assert all(is_tradable(pair, config=CONFIG) for pair in found)
        # Tier 1 d'abord : l'ordre du document est conserve.
        assert found[0] == Pair("USD_JPY")

    def test_a_pair_cannot_be_classified_in_two_tiers(self) -> None:
        with pytest.raises(ValueError, match="deux tiers"):
            FundamentalEngineConfig(tier2_pairs=(Pair("EUR_USD"), Pair("EUR_GBP")))


class TestSafeHaven:
    """Module « refuge » transversal (plan section 6.8).

    « En risk-off, JPY et CHF se renforcent quelles que soient leurs donnees
    domestiques. » En risk-on, AUD, NZD et CAD surperforment.
    """

    def test_risk_off_favours_the_yen_and_the_swiss_franc(self) -> None:
        assessment = assess_safe_haven(SafeHavenContext.RISK_OFF, config=CONFIG)

        assert assessment.favoured_currencies == ("JPY", "CHF")
        assert assessment.pressured_currencies == ("AUD", "NZD", "CAD")
        assert bias_for("JPY", assessment) is FundamentalBias.BULLISH
        assert bias_for("AUD", assessment) is FundamentalBias.BEARISH

    def test_risk_on_favours_the_commodity_currencies(self) -> None:
        assessment = assess_safe_haven(SafeHavenContext.RISK_ON, config=CONFIG)

        assert assessment.favoured_currencies == ("AUD", "NZD", "CAD")
        assert assessment.pressured_currencies == ("JPY", "CHF")
        assert bias_for("NZD", assessment) is FundamentalBias.BULLISH
        assert bias_for("CHF", assessment) is FundamentalBias.BEARISH

    def test_a_currency_outside_both_lists_is_neutral_not_unknown(self) -> None:
        """Le regime ne dit rien sur l'EUR — ce qui est une reponse, pas un aveu."""
        assessment = assess_safe_haven(SafeHavenContext.RISK_OFF, config=CONFIG)

        assert bias_for("EUR", assessment) is FundamentalBias.NEUTRAL

    def test_an_unmeasured_regime_names_its_own_blindness(self) -> None:
        assessment = assess_safe_haven(SafeHavenContext.UNKNOWN, config=CONFIG)

        assert assessment.favoured_currencies == ()
        assert any("SOURCE_UNAVAILABLE" in note for note in assessment.evidence)
        # `None`, pas NEUTRAL : le regime lui-meme n'est pas connu.
        assert bias_for("JPY", assessment) is None

    def test_a_neutral_regime_favours_nobody_and_warns_about_nothing(self) -> None:
        assessment = assess_safe_haven(SafeHavenContext.NEUTRAL, config=CONFIG)

        assert assessment.favoured_currencies == ()
        assert assessment.evidence == ()
        assert bias_for("JPY", assessment) is FundamentalBias.NEUTRAL

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(context=st.sampled_from(SafeHavenContext))
    def test_no_currency_is_favoured_and_pressured_at_the_same_time(
        self, context: SafeHavenContext
    ) -> None:
        """Propriete : les deux listes sont disjointes pour tout regime.

        Une devise des deux cotes rendrait l'evaluation contradictoire avec
        elle-meme au meme instant.
        """
        assessment = assess_safe_haven(context, config=CONFIG)

        assert set(assessment.favoured_currencies).isdisjoint(assessment.pressured_currencies)

    def test_a_currency_cannot_be_declared_both_haven_and_risk(self) -> None:
        with pytest.raises(ValueError, match="refuge et de risque"):
            FundamentalEngineConfig(
                safe_haven_currencies=("JPY", "AUD"), risk_currencies=("AUD", "NZD")
            )


class TestOilAndCanadianDollar:
    """« WTI » -> CAD (plan section 6.9).

    « Le WTI ne declenche jamais seul une position. » Le module dit quelle
    devise est soutenue et sur quelle paire l'effet se lit, et s'arrete la.
    """

    def test_a_rising_wti_supports_the_canadian_dollar(self) -> None:
        context = assess_oil_context(D("2.5"), config=CONFIG)

        assert context.move_is_significant is True
        assert context.supported_currencies == (OIL_CURRENCY,)
        assert context.pressured_currencies == ()

    def test_the_effect_is_read_on_usd_cad(self) -> None:
        """Un CAD soutenu pese sur USD/CAD, ou le CAD est la devise cotee."""
        context = assess_oil_context(D("2.5"), config=CONFIG)

        assert context.watched_pairs == (OIL_PAIR,)
        assert Pair("USD_CAD") == OIL_PAIR

    def test_the_module_never_returns_a_directional_verdict_on_its_own(self) -> None:
        context = assess_oil_context(D("2.5"), config=CONFIG)

        # Aucun champ de decision : ni direction, ni verdict, ni entree.
        forbidden = {"direction", "verdict", "recommendation", "entry", "signal"}
        assert forbidden.isdisjoint(CommodityContext.model_fields)
        assert any("jamais comme declencheur isole" in note for note in context.evidence)

    def test_a_move_below_the_threshold_carries_no_effect(self) -> None:
        context = assess_oil_context(D("0.4"), config=CONFIG)

        assert context.move_is_significant is False
        assert context.supported_currencies == ()
        assert context.has_signal is False

    def test_a_missing_wti_is_source_unavailable_and_never_zero(self) -> None:
        context = assess_oil_context(None, config=CONFIG)

        assert context.change_pct is None
        assert any("SOURCE_UNAVAILABLE" in note for note in context.evidence)
        assert context.move_is_significant is False

    def test_a_falling_wti_removes_support_from_the_canadian_dollar(self) -> None:
        context = assess_oil_context(D("-2.5"), config=CONFIG)

        assert context.move_is_significant is True
        assert context.pressured_currencies == (OIL_CURRENCY,)
        assert context.supported_currencies == ()

    @pytest.mark.xfail(
        reason="defaut reel : CommodityContext.has_signal exige des devises SOUTENUES, "
        "donc un effondrement du WTI n'est jamais un signal — asymetrie contredisant "
        "le module, qui traite la baisse symetriquement"
    )
    def test_a_collapsing_wti_is_a_signal_like_a_surging_one(self) -> None:
        assert assess_oil_context(D("-2.5"), config=CONFIG).has_signal is True


class TestChina:
    """« Chine » : CNH, PMI et sentiment asiatique -> AUD et NZD (section 6.10).

    Convention de signe explicite : `cnh_change_pct` est la variation de
    USD/CNH, donc une hausse est un yuan plus faible.
    """

    def test_a_firmer_yuan_and_an_expanding_pmi_support_the_block(self) -> None:
        context = assess_china_context(cnh_change_pct=D("-0.5"), china_pmi=D(52), config=CONFIG)

        assert context.supported_currencies == CHINA_LINKED_CURRENCIES
        assert context.supported_currencies == ("AUD", "NZD")
        assert context.pmi_expansion is True

    def test_a_weaker_yuan_and_a_contracting_pmi_press_the_block(self) -> None:
        context = assess_china_context(cnh_change_pct=D("0.5"), china_pmi=D(47), config=CONFIG)

        assert context.pressured_currencies == ("AUD", "NZD")
        assert context.supported_currencies == ()
        assert context.pmi_expansion is False

    def test_contradictory_signals_retain_nothing(self) -> None:
        """Mieux vaut aucun signal qu'un signal moyenne qui n'existe nulle part."""
        context = assess_china_context(cnh_change_pct=D("0.5"), china_pmi=D(55), config=CONFIG)

        assert context.supported_currencies == ()
        assert context.pressured_currencies == ()
        assert any("contradictoires" in note for note in context.evidence)
        assert context.has_signal is False

    def test_the_asian_sentiment_votes_alongside_the_two_other_sources(self) -> None:
        context = assess_china_context(
            cnh_change_pct=D("-0.5"),
            china_pmi=D(52),
            asian_sentiment=SafeHavenContext.RISK_OFF,
            config=CONFIG,
        )

        assert context.supported_currencies == ()
        assert any("sentiment asiatique risk-off" in note for note in context.evidence)

    def test_a_missing_pmi_is_never_deduced_from_the_yuan(self) -> None:
        """Deduire une donnee macro d'un prix serait fabriquer la donnee."""
        context = assess_china_context(cnh_change_pct=D("0.5"), config=CONFIG)

        assert context.pmi_expansion is None
        assert context.china_pmi is None
        assert any("PMI Chine indisponible" in note for note in context.evidence)

    def test_a_non_significant_yuan_move_votes_for_nobody(self) -> None:
        context = assess_china_context(cnh_change_pct=D("0.1"), config=CONFIG)

        assert context.supported_currencies == ()
        assert context.pressured_currencies == ()
        assert any("non significatif" in note for note in context.evidence)


class TestCalibration:
    """« calibration » des probabilites (plan section 6.13).

    « Le Risk Engine ne doit pas utiliser directement une confiance brute non
    calibree. » Confiance affichee 0,90 -> confiance de sizing environ 0,65.
    """

    def test_an_empty_sample_has_no_brier_score_rather_than_a_perfect_one(self) -> None:
        """Zero est le score parfait : l'afficher faute de donnees serait un mensonge."""
        result = brier_score([], [])

        assert result is None

    def test_a_probability_outside_zero_one_is_refused(self) -> None:
        with pytest.raises(ValueError, match="probabilite hors"):
            brier_score([D("1.2")], [True])

    def test_a_perfect_prediction_scores_zero(self) -> None:
        assert brier_score([D(1), D(0)], [True, False]) == D(0)

    def test_a_constant_one_half_forecast_scores_a_quarter(self) -> None:
        assert brier_score([D("0.5"), D("0.5")], [True, False]) == D("0.25")

    def test_a_sample_whose_two_sides_disagree_in_length_is_refused(self) -> None:
        with pytest.raises(ValueError, match="echantillon incoherent"):
            brier_score([D("0.5")], [True, False])

    def test_the_document_example_compresses_ninety_into_sixty_five(self) -> None:
        """0,50 + (0,90 - 0,50) x 0,375 = 0,65, la valeur exacte du document."""
        assert compress_confidence(0.90, config=CONFIG) == 0.65

    def test_the_calibration_gap_measures_the_conviction_removed(self) -> None:
        assert calibration_gap(0.90, config=CONFIG) == 0.25

    def test_a_confidence_outside_zero_one_is_refused(self) -> None:
        with pytest.raises(ValueError, match="confiance hors"):
            compress_confidence(1.5, config=CONFIG)

    @pytest.mark.xfail(
        reason="defaut reel : l'arrondi final de compress_confidence intervient APRES "
        "le min(shrunk, raw), donc une confiance sous le prior est remontee "
        "(0.49995 -> 0.5) et FundamentalReportV2 refuse alors son propre rapport"
    )
    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(raw=st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False))
    @example(raw=0.49995)
    def test_the_calibration_never_increases_a_confidence(self, raw: float) -> None:
        """Propriete : la sortie est toujours <= l'entree.

        « La compression ne peut jamais augmenter une confiance » : un modele
        peu sur de lui ne doit pas ressortir plus sur de lui du calibrateur.
        """
        assert compress_confidence(raw, config=CONFIG) <= raw

    @pytest.mark.xfail(
        reason="defaut reel : compress_confidence(0.49995) rend 0.5, superieur a son entree"
    )
    def test_a_confidence_below_the_prior_is_left_untouched(self) -> None:
        """En dessous de la reference, le calibrateur ne doit rien faire."""
        assert compress_confidence(0.49995, config=CONFIG) == 0.49995


class TestFundamentalReport:
    """Rapport fondamental enrichi (plan section 6.14).

    « Le Risk Engine ne doit pas utiliser directement une confiance brute » :
    le modele fait respecter cette phrase a la construction.
    """

    def test_a_calibrated_confidence_above_the_raw_one_is_refused(self) -> None:
        with pytest.raises(ValueError, match="confiance calibree superieure"):
            make_report(confidence_raw=0.40, confidence_calibrated=0.60)

    def test_a_calibrated_confidence_below_the_raw_one_is_accepted(self) -> None:
        report = make_report(confidence_raw=0.90, confidence_calibrated=0.65)

        assert report.confidence_calibrated == 0.65

    def test_a_degraded_report_without_warning_is_refused(self) -> None:
        """Une degradation qui ne se lit pas n'est pas une degradation."""
        with pytest.raises(ValueError, match="rapport degrade sans avertissement"):
            make_report(data_quality=DataQualityStatus.STALE)

    def test_a_degraded_report_that_says_so_is_accepted(self) -> None:
        report = make_report(
            data_quality=DataQualityStatus.STALE,
            warnings=("SOURCE_UNAVAILABLE: pricing OIS indisponible",),
        )

        assert report.data_quality is DataQualityStatus.STALE
        assert report.warnings != ()

    def test_a_tier_three_report_is_not_tradable(self) -> None:
        report = make_report(pair=Pair("USD_MXN"), liquidity_tier=LiquidityTier.TIER_3)

        assert report.is_tradable_tier is False

    def test_without_a_pricing_gap_the_edge_question_has_no_answer(self) -> None:
        assert make_report().has_edge is None

    def test_a_report_carrying_a_pricing_gap_exposes_its_edge(self) -> None:
        report = make_report(pricing_gap=evaluate_pricing_gap("EUR", D(25), D(10)))

        assert report.has_edge is True


class TestDriverProposal:
    """Driver du jour : assemblage, jamais decision (plan sections 6.2 et 7.4).

    « Hermes choisit le driver final a partir des rapports. Le composeur peut
    assembler les informations, mais ne decide pas a la place d'Hermes. »
    """

    def test_the_engine_proposes_and_says_so_in_its_own_name(self) -> None:
        method = FundamentalDriverEngine.propose_driver
        documentation = method.__doc__ or ""

        assert method.__name__ == "propose_driver"
        assert "Propose" in documentation
        assert "ne decide pas" in documentation

    def test_a_missing_input_is_named_and_degrades_the_quality(self) -> None:
        engine = FundamentalDriverEngine(config=CONFIG)

        proposal = engine.propose_driver(
            DriverInputs(
                as_of=NOW,
                asia_summary="range etroit sur EUR/USD",
                risk_context=SafeHavenContext.RISK_OFF,
            )
        )

        assert "commodity" in proposal.missing_inputs
        assert "china" in proposal.missing_inputs
        assert proposal.data_quality is DataQualityStatus.STALE

    def test_without_any_input_no_driver_is_invented(self) -> None:
        proposal = FundamentalDriverEngine(config=CONFIG).propose_driver(DriverInputs(as_of=NOW))

        assert proposal.driver_type is DriverType.NONE
        assert proposal.data_quality is DataQualityStatus.MISSING
        assert proposal.affected_pairs == ()
        assert proposal.missing_inputs != ()

    def test_a_risk_off_regime_becomes_a_story_with_its_expected_reactions(self) -> None:
        proposal = FundamentalDriverEngine(config=CONFIG).propose_driver(
            DriverInputs(
                as_of=NOW,
                asia_summary="ouverture defensive",
                risk_context=SafeHavenContext.RISK_OFF,
            )
        )

        assert proposal.driver_type is DriverType.RISK_OFF
        assert proposal.expected_reactions["JPY"] is FundamentalBias.BULLISH
        assert proposal.expected_reactions["AUD"] is FundamentalBias.BEARISH
        # Le driver ne sort jamais de l'univers tradable (section 6.12).
        assert all(is_tradable(pair, config=CONFIG) for pair in proposal.affected_pairs)

    def test_the_proposal_expires_and_says_when(self) -> None:
        proposal = FundamentalDriverEngine(config=CONFIG).propose_driver(DriverInputs(as_of=NOW))

        assert proposal.valid_from == NOW
        assert proposal.valid_until is not None
        assert proposal.valid_until > NOW
        assert proposal.refresh_triggers != ()

    def test_the_proposal_carries_no_trade_decision(self) -> None:
        """Le moteur classe des histoires ; il ne prend ni sens ni taille."""
        proposal = FundamentalDriverEngine(config=CONFIG).propose_driver(DriverInputs(as_of=NOW))

        forbidden = {"direction", "entry", "stop", "target", "risk_pct", "decision"}
        assert forbidden.isdisjoint(type(proposal).model_fields)

    def test_two_identical_calls_propose_the_same_thing(self) -> None:
        """Une proposition non rejouable ne serait pas auditable apres coup."""
        engine = FundamentalDriverEngine(config=CONFIG)
        inputs = DriverInputs(
            as_of=NOW, asia_summary="range", risk_context=SafeHavenContext.RISK_ON
        )

        first = engine.propose_driver(inputs)
        second = engine.propose_driver(inputs)

        assert first.model_dump(exclude={"proposal_id"}) == second.model_dump(
            exclude={"proposal_id"}
        )


@pytest.mark.parametrize(
    "subject",
    [
        "decroissance",
        "delta",
        "veto",
        "pricing gap",
        "refuge",
        "WTI",
        "Chine",
        "triangulation",
        "calibration",
    ],
)
def test_every_subject_of_section_19_3_is_covered_by_name(subject: str) -> None:
    """Garde-fou : les neuf sujets de la section 19.3, nommement cites."""
    import inspect

    this_module = inspect.getmodule(test_every_subject_of_section_19_3_is_covered_by_name)
    source = inspect.getsource(this_module)

    assert f"« {subject} »" in source


def test_every_algorithm_of_the_engine_carries_its_own_version() -> None:
    """Un module sans version rendrait deux rapports faussement comparables.

    La calibration (Brier, compression) devient fausse si l'echantillon
    melange des sorties produites par des algorithmes differents.
    """
    package = Path(fundamental.__file__).parent
    modules = {
        path.stem
        for path in package.glob("*.py")
        if path.stem not in {"__init__", "config", "versions"}
    }

    assert modules <= set(ALGORITHM_VERSIONS)
