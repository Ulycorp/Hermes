"""Carte des zones : determinisme, barriere as_of, score, troncature.

Critere de sortie de la phase 3 (MASTER section 38) : zones reproductibles.
"""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from domain.enums import Timeframe, ZoneStatus
from domain.models import Pair, Zone, ZoneScore
from engines.zones import ZoneEngineConfig, build_zone_map, link_confluences, overlap_ratio
from engines.zones.config import ScoringConfig
from engines.zones.scoring import score_zone
from tests.fixtures.candles import bullish_trend, make_candles
from tests.fixtures.zones import (
    daily_range_containing_h1,
    nested_h1_zones,
    support_flip_after_breakout,
    weekly_resistance,
)

D = Decimal
PAIR = Pair("EUR_USD")
CONFIG = ZoneEngineConfig()
FAR_FUTURE = datetime(2030, 1, 1, tzinfo=UTC)


class TestExitCriterion:
    def test_map_is_byte_identical_across_runs(self) -> None:
        series = {
            Timeframe.W1: weekly_resistance(),
            Timeframe.H1: nested_h1_zones(),
        }

        first = build_zone_map(PAIR, FAR_FUTURE, series, config=CONFIG)
        second = build_zone_map(PAIR, FAR_FUTURE, series, config=CONFIG)

        assert first.model_dump_json() == second.model_dump_json()

    def test_as_of_is_a_lookahead_barrier(self) -> None:
        """Une bougie posterieure a as_of ne change jamais la carte."""
        candles = support_flip_after_breakout()
        horizon = candles[17].close_time

        with_future = build_zone_map(PAIR, horizon, {Timeframe.H1: candles}, config=CONFIG)
        without_future = build_zone_map(PAIR, horizon, {Timeframe.H1: candles[:18]}, config=CONFIG)

        assert with_future.model_dump_json() == without_future.model_dump_json()

    def test_flip_is_not_visible_before_the_retest(self) -> None:
        """Avant le retest, la zone est seulement cassee — pas encore flippee."""
        candles = support_flip_after_breakout()
        before_retest = candles[19].close_time

        early = build_zone_map(PAIR, before_retest, {Timeframe.H1: candles}, config=CONFIG)
        late = build_zone_map(PAIR, FAR_FUTURE, {Timeframe.H1: candles}, config=CONFIG)

        statuses_early = {zone.status for zone in early.timeframes[Timeframe.H1].zones}
        statuses_late = {zone.status for zone in late.timeframes[Timeframe.H1].zones}
        assert ZoneStatus.FLIPPED not in statuses_early
        assert ZoneStatus.FLIPPED in statuses_late

    def test_fingerprint_tracks_configuration(self) -> None:
        series = {Timeframe.H1: nested_h1_zones()}
        custom = CONFIG.model_copy(
            update={"bounds": CONFIG.bounds.model_copy(update={"atr_buffer_factor": D("0.5")})}
        )

        default_map = build_zone_map(PAIR, FAR_FUTURE, series, config=CONFIG)
        custom_map = build_zone_map(PAIR, FAR_FUTURE, series, config=custom)

        assert default_map.config_fingerprint != custom_map.config_fingerprint
        assert default_map.config_fingerprint == CONFIG.fingerprint()


class TestMapStructure:
    def test_timeframes_are_ordered_from_weekly_down(self) -> None:
        series = {
            Timeframe.H1: nested_h1_zones(),
            Timeframe.D1: daily_range_containing_h1(),
            Timeframe.W1: weekly_resistance(),
        }

        zone_map = build_zone_map(PAIR, FAR_FUTURE, series, config=CONFIG)

        assert list(zone_map.timeframes.keys()) == [Timeframe.W1, Timeframe.D1, Timeframe.H1]

    def test_reference_price_comes_from_the_finest_timeframe(self) -> None:
        h1 = nested_h1_zones()
        series = {Timeframe.D1: daily_range_containing_h1(), Timeframe.H1: h1}

        zone_map = build_zone_map(PAIR, FAR_FUTURE, series, config=CONFIG)

        assert zone_map.reference_price is not None
        assert zone_map.reference_price.value == h1[-1].close.value

    def test_zones_are_sorted_by_score(self) -> None:
        zone_map = build_zone_map(
            PAIR, FAR_FUTURE, {Timeframe.H1: nested_h1_zones()}, config=CONFIG
        )

        scores = [zone.score.total for zone in zone_map.timeframes[Timeframe.H1].zones]
        assert scores == sorted(scores, reverse=True)

    def test_empty_series_is_reported(self) -> None:
        zone_map = build_zone_map(PAIR, FAR_FUTURE, {Timeframe.H1: []}, config=CONFIG)

        assert "NO_DATA_H1" in zone_map.warnings
        assert zone_map.timeframes[Timeframe.H1].warnings == ["NO_DATA"]
        assert zone_map.timeframes[Timeframe.H1].zones == []

    def test_short_series_reports_missing_atr(self) -> None:
        zone_map = build_zone_map(
            PAIR, FAR_FUTURE, {Timeframe.H1: make_candles(["1.10", "1.11"])}, config=CONFIG
        )

        view = zone_map.timeframes[Timeframe.H1]
        assert view.warnings == ["INSUFFICIENT_DATA_ATR"]
        assert view.zones == []

    def test_truncation_is_never_silent(self) -> None:
        capped = CONFIG.model_copy(update={"max_zones_per_timeframe": 2})

        zone_map = build_zone_map(
            PAIR, FAR_FUTURE, {Timeframe.H1: nested_h1_zones()}, config=capped
        )

        view = zone_map.timeframes[Timeframe.H1]
        assert len(view.zones) == 2
        assert any(warning.startswith("ZONES_TRUNCATED:") for warning in view.warnings)

    def test_trending_market_still_produces_zones(self) -> None:
        zone_map = build_zone_map(
            PAIR, FAR_FUTURE, {Timeframe.H1: bullish_trend(200)}, config=CONFIG
        )

        assert zone_map.timeframes[Timeframe.H1].zones


class TestScoring:
    def _zone(self, **overrides: object) -> Zone:
        base = (
            build_zone_map(PAIR, FAR_FUTURE, {Timeframe.H1: nested_h1_zones()}, config=CONFIG)
            .timeframes[Timeframe.H1]
            .zones[0]
        )
        return base.model_copy(update=overrides) if overrides else base

    def test_subscores_are_kept_for_audit(self) -> None:
        """PLAN section 40 : « conserver les sous-scores pour audit »."""
        score = self._zone().score

        assert isinstance(score, ZoneScore)
        for component in (
            score.timeframe_weight,
            score.touch_count,
            score.reaction_amplitude,
            score.recency,
            score.confluence,
            score.role_flip,
        ):
            assert D(0) <= component <= D(1)

    def test_higher_timeframe_scores_higher_all_else_equal(self) -> None:
        weekly = self._zone(timeframe=Timeframe.W1)
        hourly = self._zone(timeframe=Timeframe.H1)

        weekly_score = score_zone(weekly, candles_since_touch=0, config=ScoringConfig())
        hourly_score = score_zone(hourly, candles_since_touch=0, config=ScoringConfig())

        assert weekly_score.total > hourly_score.total

    def test_recency_decays(self) -> None:
        zone = self._zone()

        fresh = score_zone(zone, candles_since_touch=0, config=ScoringConfig())
        stale = score_zone(zone, candles_since_touch=1000, config=ScoringConfig())

        assert fresh.recency == D(1)
        assert stale.recency == D(0)
        assert fresh.total > stale.total

    def test_touch_component_saturates(self) -> None:
        config = ScoringConfig(touch_saturation=3)
        many = self._zone(touch_count=50)

        assert score_zone(many, candles_since_touch=0, config=config).touch_count == D(1)


class TestConfluence:
    def _pair_of_zones(self) -> tuple[Zone, Zone]:
        zone_map = build_zone_map(
            PAIR,
            FAR_FUTURE,
            {Timeframe.D1: daily_range_containing_h1(), Timeframe.H1: nested_h1_zones()},
            config=CONFIG,
        )
        daily = zone_map.timeframes[Timeframe.D1].zones[0]
        overlapping = [
            zone for zone in zone_map.timeframes[Timeframe.H1].zones if daily.overlap_with(zone) > 0
        ]
        return daily, overlapping[0]

    def test_ratio_is_relative_to_the_narrowest_zone(self) -> None:
        daily, hourly = self._pair_of_zones()

        assert overlap_ratio(daily, hourly) == D(1)

    def test_disjoint_zones_have_no_relation(self) -> None:
        zone_map = build_zone_map(
            PAIR, FAR_FUTURE, {Timeframe.H1: nested_h1_zones()}, config=CONFIG
        )
        zones = zone_map.timeframes[Timeframe.H1].zones
        far_apart = [zones[0], zones[-1]]

        assert overlap_ratio(far_apart[0], far_apart[1]) == D(0)

    def test_same_timeframe_zones_are_never_linked(self) -> None:
        zone_map = build_zone_map(
            PAIR, FAR_FUTURE, {Timeframe.H1: nested_h1_zones()}, config=CONFIG
        )

        linked = link_confluences(zone_map.timeframes[Timeframe.H1].zones)

        assert all(not zone.confluence for zone in linked)


class TestConfigValidation:
    def test_merge_distance_cannot_exceed_max_width(self) -> None:
        from engines.zones.config import ClusterConfig

        with pytest.raises(ValueError, match="max_width_atr"):
            ClusterConfig(merge_distance_atr=D(3), max_width_atr=D(1))

    def test_duplicate_timeframes_refused(self) -> None:
        with pytest.raises(ValueError, match="doublons"):
            ZoneEngineConfig(zone_timeframes=(Timeframe.H1, Timeframe.H1))

    def test_empty_timeframes_refused(self) -> None:
        with pytest.raises(ValueError, match="vide"):
            ZoneEngineConfig(zone_timeframes=())
