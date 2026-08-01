"""Les quatre setups intraday, leurs stops et leurs cibles (plan §9.7 a §9.12).

Un detecteur ne decide rien : il constate qu'une geometrie decrite par le
document est presente. La convention verifiee ici est celle des quatre
detecteurs : une condition **violee** annule le setup (`None`), une condition
**non evaluable** produit un avertissement nomme et n'entre jamais dans les
confirmations.

Deux invariants traversent tout le fichier :

- le stop reste derriere l'invalidation reelle, jamais rapproche pour sauver
  un ratio (section 9.11, `sheet.md` §58) ;
- le R/R minimal de 1,5 est un plafond dur : un setup qui n'y arrive pas
  n'existe pas, il ne devient pas un setup degrade.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from domain.enums import (
    Direction,
    IntradayLevelType,
    IntradaySetupType,
    NoTradeReason,
    Timeframe,
    TradingSession,
)
from domain.models import Candle, ObstacleReport, Pair, Price, SessionRange
from domain.models.intraday import IntradayLevel, IntradaySetupCandidate, LiquidityPool
from engines.calendar import TradingCalendarService
from engines.intraday import (
    DEFAULT_INTRADAY_CONFIG,
    detect_asia_continuation,
    detect_asia_range_breakout_retest,
    detect_intraday_level_pullback,
    detect_sweep_reclaim,
    evaluate_target,
    place_stop,
    stop_buffer,
    stop_for,
)
from engines.risk.config import MIN_REWARD_RISK_RATIO

D = Decimal
PAIR = Pair("EUR_USD")
CALENDAR = TradingCalendarService()
CONFIG = DEFAULT_INTRADAY_CONFIG

TRADING_DATE = date(2026, 8, 3)
TRADING_DAY_ID = UUID("11111111-2222-3333-4444-555555555555")
ASIA_START, ASIA_END = CALENDAR.asia_range_bounds(TRADING_DATE)

#: ATR(H1) de reference des setups M15 : 10 pips. Buffer de cassure 1 pip,
#: tolerance de retest 2,5 pips, buffer de stop 5 pips.
ATR = D("0.0010")
#: ATR de reference de la continuation, calee sur un range asiatique de 30 pips.
ATR_H1 = D("0.0030")

#: 10h00 Paris : dans la fenetre du breakout (09h-11h) comme dans celle de la
#: continuation (09h-12h), phase LONDON_PRIME, tres loin du flat.
NOW = datetime(2026, 8, 3, 8, 0, tzinfo=UTC)


def bar(
    start: datetime,
    index: int,
    open_: str,
    high: str,
    low: str,
    close: str,
    *,
    timeframe: Timeframe = Timeframe.M15,
) -> Candle:
    """Bougie entierement explicite, posee sur une grille reguliere."""
    open_time = start + timeframe.duration * index
    return Candle(
        pair=PAIR,
        timeframe=timeframe,
        open_time=open_time,
        close_time=open_time + timeframe.duration,
        open=Price(D(open_)),
        high=Price(D(high)),
        low=Price(D(low)),
        close=Price(D(close)),
        source="fixture",
    )


def asia_range_of(
    *,
    high: str = "1.0840",
    low: str = "1.0820",
    size_atr: Decimal | None = D(2),
    final: bool = True,
) -> SessionRange:
    """Range asiatique deja mesure, tel que le moteur de niveaux le rend.

    `size_atr` est fourni separement de l'ATR des detecteurs : le document
    normalise la taille du range par l'ATR de reference du jour, qui n'est
    pas forcement celui du timeframe d'execution.
    """
    return SessionRange(
        source="fixture",
        created_at=ASIA_END,
        updated_at=ASIA_END,
        trading_day_id=TRADING_DAY_ID,
        trading_date=TRADING_DATE,
        pair=PAIR,
        session=TradingSession.ASIA,
        starts_at=ASIA_START,
        ends_at=ASIA_END,
        high=Price(D(high)),
        low=Price(D(low)),
        range_size=D(high) - D(low),
        range_size_atr=size_atr,
        finalized_at=ASIA_END if final else None,
    )


def pool(price: str, side: str, level_type: IntradayLevelType) -> LiquidityPool:
    return LiquidityPool(pair=PAIR, price=Price(D(price)), side=side, level_type=level_type)


def level(price: str, level_type: IntradayLevelType, **overrides: object) -> IntradayLevel:
    return IntradayLevel(
        pair=PAIR,
        type=level_type,
        price=Price(D(price)),
        valid_for=TRADING_DATE,
        computed_at=NOW,
        **overrides,  # type: ignore[arg-type]
    )


#: Origine de grille des series M15 : 08h00 Paris, fin du range asiatique.
MORNING_START = ASIA_END

#: Cassure du haut du range (1.0840) a 06h30 UTC, derive, retest du bord a
#: 07h30 puis bougie de confirmation. La confirmation est la **derniere**
#: bougie de la serie : un signal plus vieux porterait un prix mort.
BREAKOUT_RETEST = [
    bar(MORNING_START, 0, "1.0830", "1.0836", "1.0828", "1.0835"),
    bar(MORNING_START, 1, "1.0835", "1.0839", "1.0833", "1.0838"),
    bar(MORNING_START, 2, "1.0838", "1.0852", "1.0837", "1.0850"),
    bar(MORNING_START, 3, "1.0850", "1.0860", "1.0848", "1.0858"),
    bar(MORNING_START, 4, "1.0858", "1.0862", "1.0852", "1.0855"),
    bar(MORNING_START, 5, "1.0855", "1.0857", "1.0846", "1.0850"),
    bar(MORNING_START, 6, "1.0850", "1.0851", "1.0838", "1.0843"),
    bar(MORNING_START, 7, "1.0843", "1.0862", "1.0842", "1.0860"),
]

#: Meme cassure, mais la bougie suivante cloture de nouveau dans le range :
#: le niveau n'a pas tenu.
BREAKOUT_LOST = [
    *BREAKOUT_RETEST[:3],
    bar(MORNING_START, 3, "1.0850", "1.0851", "1.0830", "1.0835"),
    *BREAKOUT_RETEST[4:],
]

#: Depassement de 6 pips au-dessus de l'Asia High, cloture ramenee sous le
#: bord, puis cloture de retour dans le range.
SWEEP_RECLAIM = [
    bar(MORNING_START, 0, "1.0830", "1.0836", "1.0828", "1.0834"),
    bar(MORNING_START, 1, "1.0834", "1.0838", "1.0832", "1.0836"),
    bar(MORNING_START, 2, "1.0836", "1.0846", "1.0835", "1.0838"),
    bar(MORNING_START, 3, "1.0838", "1.0839", "1.0825", "1.0828"),
]

#: Le meme depassement, sans retour : le prix reste dehors.
SWEEP_WITHOUT_RECLAIM = [
    *SWEEP_RECLAIM[:3],
    bar(MORNING_START, 3, "1.0838", "1.0850", "1.0837", "1.0848"),
]

#: Repli sur un niveau intraday puis cloture haussiere au-dessus de lui.
PULLBACK = [
    bar(MORNING_START, 5, "1.0840", "1.0842", "1.0830", "1.0832"),
    bar(MORNING_START, 6, "1.0832", "1.0834", "1.0824", "1.0826"),
    bar(MORNING_START, 7, "1.0822", "1.0836", "1.0818", "1.0834"),
]

#: Meme repli, mais la derniere bougie cloture contre le sens du trade.
PULLBACK_REJECTED = [
    *PULLBACK[:2],
    bar(MORNING_START, 7, "1.0834", "1.0836", "1.0818", "1.0822"),
]

#: Nuit asiatique nettement haussiere : 1.0800 -> 1.0830, corps 26 pips sur
#: une amplitude de 30.
CLEAN_NIGHT = [
    bar(ASIA_START, 0, "1.0802", "1.0808", "1.0800", "1.0806", timeframe=Timeframe.H1),
    bar(ASIA_START, 1, "1.0806", "1.0812", "1.0804", "1.0810", timeframe=Timeframe.H1),
    bar(ASIA_START, 2, "1.0810", "1.0816", "1.0808", "1.0814", timeframe=Timeframe.H1),
    bar(ASIA_START, 3, "1.0814", "1.0820", "1.0812", "1.0818", timeframe=Timeframe.H1),
    bar(ASIA_START, 4, "1.0818", "1.0824", "1.0816", "1.0822", timeframe=Timeframe.H1),
    bar(ASIA_START, 5, "1.0822", "1.0828", "1.0820", "1.0826", timeframe=Timeframe.H1),
    bar(ASIA_START, 6, "1.0826", "1.0830", "1.0824", "1.0828", timeframe=Timeframe.H1),
]

#: Meme amplitude, aller-retour complet : la nuit n'a rien continue.
ROUND_TRIP_NIGHT = [
    bar(ASIA_START, 0, "1.0802", "1.0808", "1.0800", "1.0806", timeframe=Timeframe.H1),
    bar(ASIA_START, 1, "1.0806", "1.0816", "1.0804", "1.0814", timeframe=Timeframe.H1),
    bar(ASIA_START, 2, "1.0814", "1.0826", "1.0812", "1.0824", timeframe=Timeframe.H1),
    bar(ASIA_START, 3, "1.0824", "1.0830", "1.0820", "1.0822", timeframe=Timeframe.H1),
    bar(ASIA_START, 4, "1.0822", "1.0824", "1.0814", "1.0816", timeframe=Timeframe.H1),
    bar(ASIA_START, 5, "1.0816", "1.0818", "1.0806", "1.0810", timeframe=Timeframe.H1),
    bar(ASIA_START, 6, "1.0810", "1.0812", "1.0804", "1.0806", timeframe=Timeframe.H1),
]

#: Poussee, repli de 14 pips, reprise au-dessus du repli.
CONTINUATION_MORNING = [
    bar(ASIA_END, 0, "1.0828", "1.0850", "1.0826", "1.0846", timeframe=Timeframe.H1),
    bar(ASIA_END, 1, "1.0846", "1.0847", "1.0836", "1.0838", timeframe=Timeframe.H1),
    bar(ASIA_END, 2, "1.0838", "1.0860", "1.0837", "1.0856", timeframe=Timeframe.H1),
]

#: Meme geometrie, reprise 14 pips plus haut : plus de 2 ATR depuis le depart.
CONTINUATION_EXTENDED = [
    *CONTINUATION_MORNING[:2],
    bar(ASIA_END, 2, "1.0838", "1.0872", "1.0837", "1.0870", timeframe=Timeframe.H1),
]

#: Repli de 5 pips seulement : pas de point d'entree, donc pas de setup.
CONTINUATION_WITHOUT_PULLBACK = [
    bar(ASIA_END, 0, "1.0828", "1.0850", "1.0826", "1.0846", timeframe=Timeframe.H1),
    bar(ASIA_END, 1, "1.0846", "1.0848", "1.0845", "1.0846", timeframe=Timeframe.H1),
    bar(ASIA_END, 2, "1.0846", "1.0860", "1.0845", "1.0856", timeframe=Timeframe.H1),
]

#: 11h00 Paris : dans la fenetre de la continuation, apres celle du breakout.
CONTINUATION_NOW = datetime(2026, 8, 3, 9, 0, tzinfo=UTC)
ASIA_NIGHT_RANGE = asia_range_of(high="1.0830", low="1.0800", size_atr=D(1))


def breakout(**overrides: object) -> IntradaySetupCandidate | None:
    base: dict[str, object] = {
        "pair": PAIR,
        "at": NOW,
        "asia": asia_range_of(),
        "atr_value": ATR,
        "calendar": CALENDAR,
        "config": CONFIG,
        "target": Price(D("1.0920")),
    }
    base.update(overrides)
    candles = base.pop("candles", BREAKOUT_RETEST)
    return detect_asia_range_breakout_retest(candles, **base)  # type: ignore[arg-type]


def sweep(**overrides: object) -> IntradaySetupCandidate | None:
    base: dict[str, object] = {
        "pair": PAIR,
        "at": datetime(2026, 8, 3, 7, 0, tzinfo=UTC),
        "asia": asia_range_of(),
        "atr_value": ATR,
        "calendar": CALENDAR,
        "config": CONFIG,
        "target": Price(D("1.0780")),
    }
    base.update(overrides)
    candles = base.pop("candles", SWEEP_RECLAIM)
    return detect_sweep_reclaim(candles, **base)  # type: ignore[arg-type]


def pullback(**overrides: object) -> IntradaySetupCandidate | None:
    base: dict[str, object] = {
        "pair": PAIR,
        "at": NOW,
        "levels": [level("1.0820", IntradayLevelType.PDL)],
        "direction": Direction.LONG,
        "atr_value": ATR,
        "calendar": CALENDAR,
        "config": CONFIG,
        "target": Price(D("1.0880")),
    }
    base.update(overrides)
    candles = base.pop("candles", PULLBACK)
    return detect_intraday_level_pullback(candles, **base)  # type: ignore[arg-type]


def continuation(**overrides: object) -> IntradaySetupCandidate | None:
    base: dict[str, object] = {
        "pair": PAIR,
        "at": CONTINUATION_NOW,
        "asia": ASIA_NIGHT_RANGE,
        "atr_value": ATR_H1,
        "calendar": CALENDAR,
        "config": CONFIG,
        "target": Price(D("1.0920")),
    }
    base.update(overrides)
    candles = base.pop("candles", [*CLEAN_NIGHT, *CONTINUATION_MORNING])
    return detect_asia_continuation(candles, **base)  # type: ignore[arg-type]


class TestAsiaRangeBreakoutRetest:
    """« Cassure du range asiatique puis retest » (section 9.7).

    Neuf conditions, dans l'ordre du document : cassure confirmee en cloture,
    direction compatible avec le driver, retest du bord, maintien du niveau,
    spread, blackout, bougie de confirmation, R/R >= 1,5.
    """

    def test_a_confirmed_breakout_then_a_held_retest_is_a_candidate(self) -> None:
        candidate = breakout(driver_direction=Direction.LONG)

        assert candidate is not None
        assert candidate.setup_type is IntradaySetupType.ASIA_RANGE_BREAKOUT_RETEST
        assert candidate.direction is Direction.LONG
        assert candidate.entry == Price(D("1.0860"))
        assert set(candidate.confirmations) >= {
            "ASIA_RANGE_FINALIZED",
            "BREAKOUT_CLOSED_OUTSIDE_RANGE",
            "EDGE_RETESTED",
            "LEVEL_HELD",
            "CONFIRMATION_CANDLE",
            "DRIVER_ALIGNED",
            "RR_ABOVE_MINIMUM",
        }

    def test_the_stop_stays_behind_the_retest_low(self) -> None:
        """Invalidation reelle 1.0838, buffer 0,5 ATR : le stop est a 1.0833."""
        candidate = breakout()

        assert candidate is not None
        assert candidate.stop.value == D("1.0838") - CONFIG.atr_stop_buffer_k * ATR
        assert candidate.stop.value < min(candle.low.value for candle in BREAKOUT_RETEST[6:])

    def test_the_declared_ratio_is_above_the_hard_minimum(self) -> None:
        candidate = breakout()

        assert candidate is not None
        assert candidate.reward_risk is not None
        assert candidate.reward_risk >= MIN_REWARD_RISK_RATIO

    def test_a_direction_contradicting_the_driver_cancels_the_setup(self) -> None:
        """« Le fondamental donne la direction » : un driver oppose annule."""
        assert breakout(driver_direction=Direction.SHORT) is None

    def test_an_unknown_driver_only_warns(self) -> None:
        """Un driver inconnu n'est pas un driver contraire : Hermes tranchera."""
        candidate = breakout()

        assert candidate is not None
        assert any("DRIVER_DIRECTION_UNKNOWN" in warning for warning in candidate.warnings)
        assert "DRIVER_ALIGNED" not in candidate.confirmations

    def test_the_pre_open_never_produces_a_breakout(self) -> None:
        """08h45 Paris : « le premier mouvement de 08h est souvent un piege ».

        Deux gardes disent non et c'est voulu : le pre-open est ferme aux
        entrees, et la fenetre 09h-11h du setup n'a pas encore commence.
        """
        at = datetime(2026, 8, 3, 6, 45, tzinfo=UTC)

        assert breakout(at=at) is None
        assert CALENDAR.evaluate_entry_time(PAIR, at).allowed is False

    def test_the_setup_does_not_exist_after_its_window_closes(self) -> None:
        """11h30 Paris : la fenetre du setup est close alors que l'horloge, elle,
        autoriserait encore une entree — c'est bien le setup qui se refuse."""
        at = datetime(2026, 8, 3, 9, 30, tzinfo=UTC)

        assert breakout(at=at) is None
        assert CALENDAR.evaluate_entry_time(PAIR, at).allowed is True

    def test_a_range_still_building_is_never_a_breakout_base(self) -> None:
        """Un bord qui grandit encore n'est pas un bord (section 9.3)."""
        assert breakout(asia=asia_range_of(final=False)) is None

    def test_a_close_returning_inside_the_range_invalidates_the_breakout(self) -> None:
        assert breakout(candles=BREAKOUT_LOST) is None

    def test_a_ratio_below_one_point_five_is_refused_outright(self) -> None:
        """Le setup n'existe pas : il ne devient pas un setup degrade."""
        assert breakout(target=Price(D("1.0870"))) is None

    def test_without_a_target_the_ratio_is_declared_unverified(self) -> None:
        candidate = breakout(target=None)

        assert candidate is not None
        assert candidate.suggested_target is None
        assert candidate.reward_risk is None
        assert any("TARGET_NOT_EVALUATED" in warning for warning in candidate.warnings)
        assert "RR_ABOVE_MINIMUM" not in candidate.confirmations

    def test_a_range_too_narrow_or_too_wide_is_refused(self) -> None:
        """« Un range trop etroit n'a pas de bord ; trop large, il a deja
        consomme le mouvement de la journee. »"""
        assert breakout(asia=asia_range_of(size_atr=D("0.3"))) is None
        assert breakout(asia=asia_range_of(size_atr=D(4))) is None

    def test_an_unnormalised_range_size_only_warns(self) -> None:
        candidate = breakout(asia=asia_range_of(size_atr=None))

        assert candidate is not None
        assert any("RANGE_SIZE_ATR_UNAVAILABLE" in warning for warning in candidate.warnings)
        assert "RANGE_SIZE_OK" not in candidate.confirmations

    def test_a_spread_above_the_ceiling_cancels_the_setup(self) -> None:
        assert breakout(spread=D("0.0005"), max_spread=D("0.0002")) is None

    def test_an_unmeasurable_spread_never_becomes_an_acceptable_spread(self) -> None:
        candidate = breakout(spread=None, max_spread=D("0.0002"))

        assert candidate is not None
        assert any("SPREAD_UNAVAILABLE" in warning for warning in candidate.warnings)
        assert "SPREAD_OK" not in candidate.confirmations


class TestSweepReclaim:
    """« Chasse de liquidite puis reprise » (section 9.8).

    « La direction du trade est celle du retour, pas celle de la meche. »
    """

    def test_a_sweep_of_the_asia_high_then_a_close_back_inside_is_a_short(self) -> None:
        candidate = sweep(driver_direction=Direction.SHORT)

        assert candidate is not None
        assert candidate.setup_type is IntradaySetupType.SWEEP_RECLAIM
        assert candidate.direction is Direction.SHORT
        assert candidate.entry == Price(D("1.0828"))
        assert set(candidate.confirmations) >= {"LIQUIDITY_SWEPT", "RECLAIM_CONFIRMED"}

    def test_the_stop_sits_beyond_the_hunted_liquidity(self) -> None:
        """Un stop pose sous l'extreme du sweep est un stop offert au prochain balayage."""
        candidate = sweep()

        assert candidate is not None
        swept = max(candle.high.value for candle in SWEEP_RECLAIM)
        assert swept == D("1.0846")
        assert candidate.stop.value > swept
        assert candidate.quality_inputs["swept_extreme"] == "1.0846"

    def test_an_overshoot_without_reclaim_produces_nothing(self) -> None:
        """Sans retour dans le range, la chasse est une cassure en cours."""
        assert sweep(candles=SWEEP_WITHOUT_RECLAIM) is None

    def test_a_penetration_too_deep_is_a_break_not_a_hunt(self) -> None:
        deep = [
            *SWEEP_RECLAIM[:2],
            bar(MORNING_START, 2, "1.0836", "1.0857", "1.0835", "1.0838"),
            SWEEP_RECLAIM[3],
        ]

        assert sweep(candles=deep) is None

    def test_a_penetration_too_shallow_never_reached_the_liquidity(self) -> None:
        shallow = [
            *SWEEP_RECLAIM[:2],
            bar(MORNING_START, 2, "1.0836", "1.08405", "1.0835", "1.0838"),
            SWEEP_RECLAIM[3],
        ]

        assert sweep(candles=shallow) is None

    def test_a_hunted_pool_is_confirmed_by_name(self) -> None:
        candidate = sweep(pools=(pool("1.0840", "ABOVE", IntradayLevelType.ASIA_HIGH),))

        assert candidate is not None
        assert "LIQUIDITY_POOL_HUNTED" in candidate.confirmations

    def test_pools_all_out_of_reach_cancel_the_setup(self) -> None:
        """Des poches connues mais aucune a portee : rien n'a ete chasse."""
        assert sweep(pools=(pool("1.0900", "ABOVE", IntradayLevelType.PDH),)) is None

    def test_an_unknown_pool_only_warns(self) -> None:
        """Aucune poche fournie signifie « non evaluable », pas « validee »."""
        candidate = sweep()

        assert candidate is not None
        assert any("LIQUIDITY_POOL_UNKNOWN" in warning for warning in candidate.warnings)
        assert "LIQUIDITY_POOL_HUNTED" not in candidate.confirmations

    def test_a_direction_contradicting_the_driver_cancels_the_setup(self) -> None:
        assert sweep(driver_direction=Direction.LONG) is None

    def test_a_range_still_building_is_never_a_sweep_base(self) -> None:
        assert sweep(asia=asia_range_of(final=False)) is None


class TestIntradayLevelPullback:
    """« Pullback sur un niveau de la carte » (section 9.9).

    Niveaux acceptes : PDH, PDL, zone H4, VWAP, bord du range, niveau
    post-news. « VWAP ne declenche jamais seul » : ce qui declenche est la
    reaction du prix, confirmee en cloture.
    """

    def test_a_reaction_on_the_previous_day_low_is_a_candidate(self) -> None:
        candidate = pullback(driver_direction=Direction.LONG)

        assert candidate is not None
        assert candidate.setup_type is IntradaySetupType.INTRADAY_LEVEL_PULLBACK
        assert candidate.entry == Price(D("1.0834"))
        assert candidate.quality_inputs["level_type"] == IntradayLevelType.PDL.value
        assert set(candidate.confirmations) >= {"LEVEL_PULLBACK", "CLOSE_REACTION"}

    def test_the_stop_stays_behind_the_level_and_the_wick(self) -> None:
        """Invalidation = min(plus bas de la bougie, prix du niveau) = 1.0818."""
        candidate = pullback()

        assert candidate is not None
        assert candidate.stop.value == D("1.0818") - CONFIG.atr_stop_buffer_k * ATR
        assert candidate.stop.value < PULLBACK[-1].low.value

    def test_the_vwap_is_one_support_among_others(self) -> None:
        candidate = pullback(levels=[level("1.0820", IntradayLevelType.SESSION_VWAP)])

        assert candidate is not None
        assert candidate.quality_inputs["level_type"] == IntradayLevelType.SESSION_VWAP.value

    def test_an_overnight_zone_edge_also_supports_a_pullback(self) -> None:
        candidate = pullback(levels=[level("1.0820", IntradayLevelType.H4_OVERNIGHT_SUPPORT)])

        assert candidate is not None
        assert (
            candidate.quality_inputs["level_type"] == IntradayLevelType.H4_OVERNIGHT_SUPPORT.value
        )

    def test_a_post_news_level_is_an_accepted_support(self) -> None:
        candidate = pullback(levels=[level("1.0820", IntradayLevelType.POST_NEWS_RETEST)])

        assert candidate is not None
        assert candidate.quality_inputs["level_type"] == IntradayLevelType.POST_NEWS_RETEST.value

    def test_a_broken_level_is_never_retested_in_its_old_role(self) -> None:
        """Il a change de camp : le retester reviendrait a trader un souvenir."""
        broken = level("1.0820", IntradayLevelType.PDL, broken_at=NOW - timedelta(hours=2))

        assert pullback(levels=[broken]) is None

    def test_a_level_outside_the_allowed_types_is_ignored(self) -> None:
        assert pullback(levels=[level("1.0820", IntradayLevelType.SESSION_HIGH)]) is None

    def test_a_close_against_the_direction_is_not_a_pullback(self) -> None:
        """Une bougie qui touche le niveau et cloture contre le sens du trade
        est un debut de cassure, pas un appui."""
        assert pullback(candles=PULLBACK_REJECTED) is None

    def test_a_level_out_of_reach_supports_nothing(self) -> None:
        assert pullback(levels=[level("1.0700", IntradayLevelType.PDL)]) is None


class TestAsiaContinuation:
    """« Continuation du mouvement asiatique » (section 9.10).

    Cinq conditions : mouvement propre, driver aligne, pas d'extension
    excessive, pullback disponible, fenetre europeenne compatible.
    """

    def test_a_clean_asia_move_with_a_pullback_resumes(self) -> None:
        candidate = continuation(driver_direction=Direction.LONG)

        assert candidate is not None
        assert candidate.setup_type is IntradaySetupType.ASIA_CONTINUATION
        assert candidate.direction is Direction.LONG
        assert candidate.entry == Price(D("1.0856"))
        assert set(candidate.confirmations) >= {
            "CLEAN_ASIA_MOVE",
            "PULLBACK_AVAILABLE",
            "MOVE_RESUMED",
            "EXTENSION_ACCEPTABLE",
        }

    def test_the_stop_stays_behind_the_pullback_extreme(self) -> None:
        """L'invalidation est l'extreme du repli (1.0836), pas le bord du range."""
        candidate = continuation()

        assert candidate is not None
        assert candidate.stop.value == D("1.0836") - CONFIG.atr_stop_buffer_k * ATR_H1

    def test_a_round_trip_night_continues_nothing(self) -> None:
        """« Une session qui fait l'aller-retour n'a rien continue. »"""
        assert continuation(candles=[*ROUND_TRIP_NIGHT, *CONTINUATION_MORNING]) is None

    def test_an_entry_too_extended_is_refused(self) -> None:
        """Entrer apres deux ATR place le stop trop loin et la cible dans le vide."""
        assert (
            continuation(candles=[*CLEAN_NIGHT, *CONTINUATION_EXTENDED], target=Price(D("1.0940")))
            is None
        )

    def test_without_a_pullback_there_is_no_continuation(self) -> None:
        assert continuation(candles=[*CLEAN_NIGHT, *CONTINUATION_WITHOUT_PULLBACK]) is None

    def test_the_setup_does_not_exist_after_its_window_closes(self) -> None:
        """12h00 Paris : la fenetre de continuation 09h-12h est fermee, alors
        que l'horloge autoriserait encore une entree sur la paire."""
        at = datetime(2026, 8, 3, 10, 0, tzinfo=UTC)

        assert continuation(at=at) is None
        assert CALENDAR.evaluate_entry_time(PAIR, at).allowed is True

    def test_a_direction_contradicting_the_driver_cancels_the_setup(self) -> None:
        assert continuation(driver_direction=Direction.SHORT) is None

    def test_the_extension_is_measured_and_kept_for_the_audit(self) -> None:
        candidate = continuation()

        assert candidate is not None
        assert D(candidate.quality_inputs["extension_atr"]) <= CONFIG.max_extension_atr
        assert D(candidate.quality_inputs["asia_body_ratio"]) >= CONFIG.continuation_min_body_ratio


class TestStops:
    """« buffer = max(k x ATR(H1), distance au-dela du pool) » (section 9.11).

    Prendre le maximum, jamais la moyenne : une moyenne accepterait d'etre a
    l'interieur de l'une des deux zones dangereuses.
    """

    def test_without_a_pool_only_the_volatility_term_remains(self) -> None:
        buffer = stop_buffer(atr=ATR, liquidity_pool_distance=None, config=CONFIG)

        assert buffer == CONFIG.atr_stop_buffer_k * ATR

    def test_a_distant_pool_pushes_the_stop_further(self) -> None:
        buffer = stop_buffer(atr=ATR, liquidity_pool_distance=D("0.0020"), config=CONFIG)

        assert buffer == D("0.0020") + CONFIG.liquidity_pool_buffer_atr * ATR
        assert buffer > CONFIG.atr_stop_buffer_k * ATR

    def test_the_volatility_term_wins_when_the_pool_is_close(self) -> None:
        buffer = stop_buffer(atr=ATR, liquidity_pool_distance=D("0.0001"), config=CONFIG)

        assert buffer == CONFIG.atr_stop_buffer_k * ATR

    def test_the_stop_is_placed_on_the_far_side_of_the_invalidation(self) -> None:
        invalidation = Price(D("1.0800"))

        long_stop = place_stop(
            invalidation=invalidation, direction=Direction.LONG, buffer=D("0.0005")
        )
        short_stop = place_stop(
            invalidation=invalidation, direction=Direction.SHORT, buffer=D("0.0005")
        )

        assert long_stop.value == D("1.0795")
        assert short_stop.value == D("1.0805")

    def test_a_nearby_pool_is_stepped_over_by_the_full_stop(self) -> None:
        pools = (pool("1.0798", "BELOW", IntradayLevelType.ASIA_LOW),)

        stop = stop_for(
            invalidation=Price(D("1.0800")),
            direction=Direction.LONG,
            atr=ATR,
            pools=pools,
            config=CONFIG,
        )

        assert stop.value < D("1.0798")

    def test_an_invalid_atr_is_refused_rather_than_used(self) -> None:
        """Un ATR nul est une serie corrompue, pas une volatilite nulle."""
        with pytest.raises(ValueError, match="ATR invalide"):
            stop_buffer(atr=D(0), liquidity_pool_distance=None, config=CONFIG)

    def test_a_negative_pool_distance_is_refused(self) -> None:
        with pytest.raises(ValueError, match="distance de pool negative"):
            stop_buffer(atr=ATR, liquidity_pool_distance=D("-0.0001"), config=CONFIG)

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(
        atr_points=st.integers(min_value=1, max_value=500),
        pool_points=st.integers(min_value=0, max_value=2000),
    )
    def test_the_buffer_never_falls_below_the_volatility_term(
        self, atr_points: int, pool_points: int
    ) -> None:
        """Propriete du max : le stop reste hors de portee du bruit, toujours.

        Un buffer inferieur a `k x ATR` signifierait que la prise en compte
        de la liquidite a *rapproche* le stop — exactement ce que la regle
        interdit.
        """
        atr = D(atr_points) / D(100000)
        distance = D(pool_points) / D(100000)

        buffer = stop_buffer(atr=atr, liquidity_pool_distance=distance, config=CONFIG)

        assert buffer >= CONFIG.atr_stop_buffer_k * atr
        assert buffer >= distance


class TestTargets:
    """« time_to_flat contre estimated_time_to_target » (section 9.12).

    Ce qui n'est jamais fait : rapprocher le stop pour que le R/R tienne.
    """

    def test_a_target_out_of_reach_before_the_flat_is_brought_closer(self) -> None:
        near = level("1.0856", IntradayLevelType.SESSION_HIGH)
        far = level("1.0900", IntradayLevelType.PDH)

        evaluation = evaluate_target(
            pair=PAIR,
            direction=Direction.LONG,
            entry=Price(D("1.0850")),
            stop=Price(D("1.0847")),
            at=datetime(2026, 8, 3, 19, 0, tzinfo=UTC),
            calendar=CALENDAR,
            config=CONFIG,
            levels=[near, far],
            requested_target=Price(D("1.0900")),
            atr_value=ATR,
        )

        assert evaluation.verdict == "TARGET_ADJUSTED"
        assert evaluation.target == Price(D("1.08550"))
        assert evaluation.requested_target == Price(D("1.0900"))
        assert evaluation.reward_risk is not None
        assert evaluation.reward_risk >= MIN_REWARD_RISK_RATIO
        # Le stop n'a pas bouge d'un point pour permettre l'ajustement.
        assert evaluation.stop == Price(D("1.0847"))

    def test_a_target_out_of_reach_with_no_alternative_is_refused(self) -> None:
        far = level("1.0900", IntradayLevelType.PDH)

        evaluation = evaluate_target(
            pair=PAIR,
            direction=Direction.LONG,
            entry=Price(D("1.0850")),
            stop=Price(D("1.0847")),
            at=datetime(2026, 8, 3, 19, 0, tzinfo=UTC),
            calendar=CALENDAR,
            config=CONFIG,
            levels=[far],
            requested_target=Price(D("1.0900")),
            atr_value=ATR,
        )

        assert evaluation.verdict == "NO_TRADE"
        assert evaluation.reasons == (NoTradeReason.TIME_TO_FLAT_INSUFFICIENT,)
        assert any("TARGET_UNREACHABLE" in warning for warning in evaluation.warnings)
        assert evaluation.is_tradable is False

    def test_the_ratio_is_never_saved_by_moving_the_stop(self) -> None:
        """R/R 1,2 sur le prochain niveau : c'est un refus, pas un stop resserre."""
        near = level("1.0875", IntradayLevelType.SESSION_HIGH)

        evaluation = evaluate_target(
            pair=PAIR,
            direction=Direction.LONG,
            entry=Price(D("1.0850")),
            stop=Price(D("1.0830")),
            at=NOW,
            calendar=CALENDAR,
            config=CONFIG,
            levels=[near],
            atr_value=ATR,
        )

        assert evaluation.verdict == "NO_TRADE"
        assert evaluation.reasons == (NoTradeReason.RR_TOO_LOW,)
        assert evaluation.stop == Price(D("1.0830"))
        assert evaluation.target is None

    def test_a_structural_zone_caps_the_target(self) -> None:
        """« Une zone entre l'entree et l'objectif est un fait, pas une opinion. »"""
        report = ObstacleReport(
            pair=PAIR,
            direction=Direction.LONG,
            entry=Price(D("1.0850")),
            target=Price(D("1.0900")),
            suggested_target=Price(D("1.0870")),
            algorithm_version="1.0.0",
        )

        evaluation = evaluate_target(
            pair=PAIR,
            direction=Direction.LONG,
            entry=Price(D("1.0850")),
            stop=Price(D("1.0840")),
            at=NOW,
            calendar=CALENDAR,
            config=CONFIG,
            levels=[level("1.0900", IntradayLevelType.PDH)],
            obstacles=report,
            atr_value=ATR,
        )

        assert evaluation.verdict == "TARGET_ADJUSTED"
        assert evaluation.target == Price(D("1.0870"))
        assert any("TARGET_CAPPED_BY_ZONE" in warning for warning in evaluation.warnings)

    def test_too_little_time_before_the_flat_refuses_outright(self) -> None:
        """Le flat est une contrainte physique : quinze minutes ne suffisent pas."""
        evaluation = evaluate_target(
            pair=PAIR,
            direction=Direction.LONG,
            entry=Price(D("1.0850")),
            stop=Price(D("1.0840")),
            at=datetime(2026, 8, 3, 20, 30, tzinfo=UTC),
            calendar=CALENDAR,
            config=CONFIG,
            levels=[level("1.0900", IntradayLevelType.PDH)],
            atr_value=ATR,
        )

        assert evaluation.verdict == "NO_TRADE"
        assert evaluation.reasons == (NoTradeReason.TIME_TO_FLAT_INSUFFICIENT,)
        assert evaluation.time_to_flat_seconds == 900

    def test_without_an_atr_reachability_is_not_claimed(self) -> None:
        evaluation = evaluate_target(
            pair=PAIR,
            direction=Direction.LONG,
            entry=Price(D("1.0850")),
            stop=Price(D("1.0820")),
            at=NOW,
            calendar=CALENDAR,
            config=CONFIG,
            levels=[level("1.0900", IntradayLevelType.PDH)],
            atr_value=None,
        )

        assert evaluation.estimated_time_to_target_seconds is None
        assert any("TIME_TO_TARGET_UNKNOWN" in warning for warning in evaluation.warnings)
        assert any("ATR_UNAVAILABLE" in warning for warning in evaluation.warnings)

    def test_no_level_ahead_of_the_entry_means_no_target(self) -> None:
        evaluation = evaluate_target(
            pair=PAIR,
            direction=Direction.LONG,
            entry=Price(D("1.0850")),
            stop=Price(D("1.0840")),
            at=NOW,
            calendar=CALENDAR,
            config=CONFIG,
            levels=[level("1.0800", IntradayLevelType.PDL)],
            atr_value=ATR,
        )

        assert evaluation.verdict == "NO_TRADE"
        assert evaluation.reasons == (NoTradeReason.NO_EDGE,)
        assert any("NO_TARGET_CANDIDATE" in warning for warning in evaluation.warnings)


def test_every_setup_type_of_section_nine_has_a_detector() -> None:
    """Un type sans detecteur serait un setup que le document decrit et que
    le systeme ne verra jamais."""
    detectors = {
        IntradaySetupType.ASIA_RANGE_BREAKOUT_RETEST: detect_asia_range_breakout_retest,
        IntradaySetupType.SWEEP_RECLAIM: detect_sweep_reclaim,
        IntradaySetupType.INTRADAY_LEVEL_PULLBACK: detect_intraday_level_pullback,
        IntradaySetupType.ASIA_CONTINUATION: detect_asia_continuation,
    }

    assert set(detectors) == set(IntradaySetupType)


def test_a_candidate_carries_neither_size_nor_verdict() -> None:
    """« Un candidat n'est pas un ordre » : ni taille, ni decision, ni jeton."""
    forbidden = {
        "size",
        "quantity",
        "risk_pct",
        "verdict",
        "decision",
        "approval",
        "approval_token",
    }

    assert forbidden & set(IntradaySetupCandidate.model_fields) == set()


def test_the_minimum_ratio_is_never_redefined_by_the_intraday_config() -> None:
    """Le repliquer en configuration intraday permettrait de le contourner
    par un fichier : il reste gele dans le Risk Engine (`sheet.md` §58)."""
    minimum = MIN_REWARD_RISK_RATIO

    assert minimum == D("1.5")
    assert not [name for name in type(CONFIG).model_fields if "reward" in name]
