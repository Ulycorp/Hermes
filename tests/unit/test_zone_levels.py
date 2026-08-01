"""Niveaux candidats et clustering (PLAN sections 37-38)."""

from decimal import Decimal

import pytest

from domain.enums import LevelOrigin, SwingKind, Timeframe
from domain.models import CandidateLevel, Price, Swing
from engines.zones.clustering import cluster_levels
from engines.zones.config import ClusterConfig, LevelConfig
from engines.zones.levels import extract_levels
from tests.fixtures.candles import START
from tests.fixtures.zones import bars

D = Decimal


def level(
    price: str, *, index: int = 0, origin: LevelOrigin = LevelOrigin.SWING_HIGH
) -> CandidateLevel:
    at = START + Timeframe.H1.duration * index
    return CandidateLevel(price=Price(D(price)), origin=origin, at=at, confirmed_at=at)


class TestExtractLevels:
    def test_swings_become_levels_with_their_confirmation(self) -> None:
        candles = bars([("1.1000", "1.1010", "1.0990", "1.1005")] * 3)
        swing = Swing(
            kind=SwingKind.HIGH,
            at=candles[0].open_time,
            price=Price(D("1.1010")),
            prominence=D("0.0020"),
            confirmed_at=candles[2].close_time,
        )

        levels = extract_levels(candles, [swing], [D("0.0010")] * 3, config=LevelConfig())

        swing_levels = [lv for lv in levels if lv.origin is LevelOrigin.SWING_HIGH]
        assert len(swing_levels) == 1
        assert swing_levels[0].price.value == D("1.1010")
        assert swing_levels[0].confirmed_at == candles[2].close_time

    def test_swing_low_maps_to_swing_low_origin(self) -> None:
        candles = bars([("1.1000", "1.1010", "1.0990", "1.1005")] * 3)
        swing = Swing(
            kind=SwingKind.LOW,
            at=candles[0].open_time,
            price=Price(D("1.0990")),
            prominence=D("0.0020"),
            confirmed_at=candles[2].close_time,
        )

        levels = extract_levels(candles, [swing], [D("0.0010")] * 3, config=LevelConfig())

        assert any(lv.origin is LevelOrigin.SWING_LOW for lv in levels)

    def test_consolidation_bounds_are_emitted(self) -> None:
        """Cinq bougies dans un mouchoir de poche : deux bornes de zone."""
        candles = bars([("1.1000", "1.1004", "1.0996", "1.1001")] * 6)

        levels = extract_levels(
            candles,
            [],
            [D("0.0020")] * 6,
            config=LevelConfig(enable_breakout_origins=False, enable_reactions=False),
        )

        origins = {lv.origin for lv in levels}
        assert origins == {LevelOrigin.CONSOLIDATION_HIGH, LevelOrigin.CONSOLIDATION_LOW}
        assert any(lv.price.value == D("1.1004") for lv in levels)
        assert any(lv.price.value == D("1.0996") for lv in levels)

    def test_wide_window_is_not_a_consolidation(self) -> None:
        candles = bars([("1.1000", "1.1100", "1.0900", "1.1050")] * 6)

        levels = extract_levels(
            candles,
            [],
            [D("0.0010")] * 6,
            config=LevelConfig(enable_breakout_origins=False, enable_reactions=False),
        )

        assert levels == []

    def test_impulse_produces_its_origin(self) -> None:
        """Impulsion haussiere : l'origine est le plus bas de la bougie."""
        candles = bars([("1.1000", "1.1060", "1.0995", "1.1050")])

        levels = extract_levels(
            candles,
            [],
            [D("0.0020")],
            config=LevelConfig(enable_consolidations=False, enable_reactions=False),
        )

        assert len(levels) == 1
        assert levels[0].origin is LevelOrigin.BREAKOUT_ORIGIN
        assert levels[0].price.value == D("1.0995")

    def test_bearish_impulse_origin_is_the_high(self) -> None:
        candles = bars([("1.1050", "1.1055", "1.0990", "1.1000")])

        levels = extract_levels(
            candles,
            [],
            [D("0.0020")],
            config=LevelConfig(enable_consolidations=False, enable_reactions=False),
        )

        assert levels[0].price.value == D("1.1055")

    def test_long_wick_produces_a_reaction_level(self) -> None:
        candles = bars([("1.1000", "1.1005", "1.0960", "1.1002")])

        levels = extract_levels(
            candles,
            [],
            [D("0.0020")],
            config=LevelConfig(enable_consolidations=False, enable_breakout_origins=False),
        )

        assert [lv.origin for lv in levels] == [LevelOrigin.REACTION_LOW]
        assert levels[0].price.value == D("1.0960")

    def test_warmup_without_atr_emits_nothing(self) -> None:
        """Sans ATR, les seuils ne sont pas normalisables : aucun niveau."""
        candles = bars([("1.1000", "1.1060", "1.0995", "1.1050")] * 6)

        levels = extract_levels(candles, [], [None] * 6, config=LevelConfig())

        assert levels == []

    def test_misaligned_atr_refused(self) -> None:
        candles = bars([("1.1000", "1.1010", "1.0990", "1.1005")] * 3)

        with pytest.raises(ValueError, match="non alignee"):
            extract_levels(candles, [], [D("0.001")], config=LevelConfig())

    def test_levels_are_sorted_canonically(self) -> None:
        candles = bars([("1.1000", "1.1080", "1.0930", "1.1060")] * 4)

        levels = extract_levels(candles, [], [D("0.0020")] * 4, config=LevelConfig())

        prices = [lv.price.value for lv in levels]
        assert prices == sorted(prices)


class TestClustering:
    CONFIG = ClusterConfig(merge_distance_atr=D("0.5"), max_width_atr=D("2.0"))

    def test_close_levels_merge(self) -> None:
        levels = [level("1.1000"), level("1.1002", index=1), level("1.1004", index=2)]

        clusters = cluster_levels(levels, atr=D("0.0010"), config=self.CONFIG)

        assert len(clusters) == 1
        assert len(clusters[0]) == 3

    def test_distant_levels_stay_separate(self) -> None:
        levels = [level("1.1000"), level("1.1050", index=1)]

        clusters = cluster_levels(levels, atr=D("0.0010"), config=self.CONFIG)

        assert len(clusters) == 2

    def test_chaining_is_bounded_by_max_width(self) -> None:
        """Une derive continue ne doit pas fusionner en une zone geante."""
        levels = [level(str(D("1.1000") + D("0.0004") * i), index=i) for i in range(12)]

        clusters = cluster_levels(levels, atr=D("0.0010"), config=self.CONFIG)

        assert len(clusters) > 1
        for cluster in clusters:
            width = max(lv.price.value for lv in cluster) - min(lv.price.value for lv in cluster)
            assert width <= D("0.0020")  # max_width_atr x ATR

    def test_result_is_independent_of_input_order(self) -> None:
        levels = [level("1.1000"), level("1.1002", index=1), level("1.1050", index=2)]

        forward = cluster_levels(levels, atr=D("0.0010"), config=self.CONFIG)
        backward = cluster_levels(list(reversed(levels)), atr=D("0.0010"), config=self.CONFIG)

        assert forward == backward

    def test_empty_input(self) -> None:
        assert cluster_levels([], atr=D("0.0010"), config=self.CONFIG) == []

    @pytest.mark.parametrize("atr", [D(0), D("-0.001")])
    def test_invalid_atr_refused(self, atr: Decimal) -> None:
        with pytest.raises(ValueError, match="ATR invalide"):
            cluster_levels([level("1.1000")], atr=atr, config=self.CONFIG)
