"""Figures de chandeliers (PLAN section 28, strategie section 12)."""

from decimal import Decimal

import pytest

from domain.enums import CandlePatternType, PatternDirection
from engines.technical.candlesticks import detect_last, detect_patterns_at
from engines.technical.config import PatternConfig
from tests.fixtures.candles import candle, engulfing_setup

D = Decimal
CONFIG = PatternConfig()


class TestEngulfing:
    def test_bullish_engulfing(self) -> None:
        candles = [
            candle("10.00", "10.05", "9.45", "9.50", index=0),  # baissiere
            candle("9.40", "10.30", "9.35", "10.20", index=1),  # engloutit
        ]

        matches = detect_last(candles, config=CONFIG)

        engulfing = [m for m in matches if m.pattern is CandlePatternType.BULLISH_ENGULFING]
        assert len(engulfing) == 1
        match = engulfing[0]
        assert match.direction is PatternDirection.BULLISH
        assert match.candle_open_times == [candles[0].open_time, candles[1].open_time]
        assert match.envelope_high.value == D("10.30")
        assert match.envelope_low.value == D("9.35")
        assert match.signal_close_time == candles[1].close_time
        # corps 0.80 vs 0.50 -> force = round(0.8/0.5*50) = 80.
        assert match.strength == 80

    def test_bearish_engulfing(self) -> None:
        candles = [
            candle("9.50", "10.05", "9.45", "10.00", index=0),  # haussiere
            candle("10.10", "10.15", "9.30", "9.40", index=1),  # engloutit
        ]

        matches = detect_last(candles, config=CONFIG)

        assert any(m.pattern is CandlePatternType.BEARISH_ENGULFING for m in matches)

    def test_same_direction_is_not_engulfing(self) -> None:
        candles = [
            candle("9.50", "10.05", "9.45", "10.00", index=0),
            candle("10.00", "10.60", "9.95", "10.50", index=1),
        ]

        matches = detect_last(candles, config=CONFIG)

        assert not any("ENGULFING" in m.pattern.value for m in matches)

    def test_partial_cover_is_not_engulfing(self) -> None:
        candles = [
            candle("10.00", "10.05", "9.45", "9.50", index=0),
            candle("9.60", "10.30", "9.55", "10.20", index=1),  # open > prev close
        ]

        matches = detect_last(candles, config=CONFIG)

        assert not any("ENGULFING" in m.pattern.value for m in matches)

    def test_fixture_dataset_ends_with_bullish_engulfing(self) -> None:
        """Jeu fixe impose par PLAN section 33."""
        matches = detect_last(engulfing_setup(), config=CONFIG)

        assert any(m.pattern is CandlePatternType.BULLISH_ENGULFING for m in matches)


class TestRejectionCandles:
    def test_bullish_pin_bar_and_hammer_both_reported(self) -> None:
        """Un marteau est aussi un pin bar haussier : les deux sont signales."""
        c = candle("10.00", "10.15", "9.50", "10.10", index=0)

        matches = detect_last([c], config=CONFIG)

        kinds = {m.pattern for m in matches}
        assert CandlePatternType.PIN_BAR in kinds
        assert CandlePatternType.HAMMER in kinds
        assert all(m.direction is PatternDirection.BULLISH for m in matches)
        # meche basse 0.5 / amplitude 0.65 -> force 77.
        pin = next(m for m in matches if m.pattern is CandlePatternType.PIN_BAR)
        assert pin.strength == 77

    def test_shooting_star(self) -> None:
        c = candle("10.00", "10.50", "9.90", "9.95", index=0)

        matches = detect_last([c], config=CONFIG)

        kinds = {m.pattern for m in matches}
        assert CandlePatternType.SHOOTING_STAR in kinds
        assert CandlePatternType.PIN_BAR in kinds
        assert all(m.direction is PatternDirection.BEARISH for m in matches)

    def test_balanced_candle_matches_nothing(self) -> None:
        c = candle("10.00", "10.40", "9.90", "10.30", index=0)

        assert detect_last([c], config=CONFIG) == []


class TestStarPatterns:
    STAR_CANDLES = (
        candle("12.00", "12.05", "9.95", "10.00", index=0),  # forte baissiere
        candle("9.90", "10.10", "9.80", "10.05", index=1),  # petit corps
        candle("10.10", "11.45", "10.05", "11.40", index=2),  # cloture > milieu
    )

    def test_disabled_by_default(self) -> None:
        """Le document metier ne les retient que si les tests le confirment."""
        matches = detect_last(list(self.STAR_CANDLES), config=CONFIG)

        assert not any("STAR" in m.pattern.value for m in matches)

    def test_morning_star_when_enabled(self) -> None:
        enabled = PatternConfig(enable_star_patterns=True)

        matches = detect_last(list(self.STAR_CANDLES), config=enabled)

        star = [m for m in matches if m.pattern is CandlePatternType.MORNING_STAR]
        assert len(star) == 1
        assert star[0].direction is PatternDirection.BULLISH
        assert len(star[0].candle_open_times) == 3


class TestApi:
    def test_out_of_range_index_refused(self) -> None:
        c = candle("10.00", "10.15", "9.50", "10.10", index=0)

        with pytest.raises(ValueError, match="index hors serie"):
            detect_patterns_at([c], 3, config=CONFIG)

    def test_negative_index_is_supported(self) -> None:
        c = candle("10.00", "10.15", "9.50", "10.10", index=0)

        assert detect_patterns_at([c], -1, config=CONFIG) == detect_last([c], config=CONFIG)

    def test_empty_series(self) -> None:
        assert detect_last([], config=CONFIG) == []
