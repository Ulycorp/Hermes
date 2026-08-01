"""Indicateurs : valeurs exactes et proprietes (PLAN sections 25 et 33)."""

from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from engines.technical.indicators import (
    atr,
    bollinger,
    ema,
    percentile_rank,
    rsi,
    sma,
    true_ranges,
)

D = Decimal

#: Series de prix plausibles (Decimal a 5 decimales, strictement positives).
price_series = st.lists(
    st.decimals(
        min_value=D("0.5"), max_value=D("2.0"), places=5, allow_nan=False, allow_infinity=False
    ),
    min_size=1,
    max_size=80,
)


class TestSma:
    def test_exact_values(self) -> None:
        values = [D(1), D(2), D(3), D(4), D(5)]

        assert sma(values, 3) == [None, None, D(2), D(3), D(4)]

    def test_too_short_series_is_all_none(self) -> None:
        assert sma([D(1), D(2)], 3) == [None, None]

    def test_invalid_period_refused(self) -> None:
        with pytest.raises(ValueError, match="periode invalide"):
            sma([D(1)], 0)


class TestEma:
    def test_exact_values_with_terminating_coefficient(self) -> None:
        """period=3 -> k = 2/4 = 0.5 : chaque etape est exacte a la main.

        seed = (1+2+3)/3 = 2 ; puis (4-2)*0.5+2 = 3 ; puis (5-3)*0.5+3 = 4.
        """
        values = [D(1), D(2), D(3), D(4), D(5)]

        assert ema(values, 3) == [None, None, D(2), D(3), D(4)]

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(values=price_series, period=st.integers(min_value=1, max_value=10))
    def test_deterministic_and_aligned(self, values: list[Decimal], period: int) -> None:
        first = ema(values, period)
        second = ema(values, period)

        assert first == second
        assert len(first) == len(values)
        # Warmup : exactement period-1 None en tete, puis aucune valeur nulle.
        warmup = min(period - 1, len(values))
        assert all(value is None for value in first[:warmup])
        assert all(value is not None for value in first[warmup:])

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(values=price_series, period=st.integers(min_value=1, max_value=10))
    def test_no_nan_after_warmup(self, values: list[Decimal], period: int) -> None:
        assert all(v.is_finite() for v in ema(values, period) if v is not None)

    def test_no_lookahead_prefix_stability(self) -> None:
        """La valeur EMA a l'indice i ne depend jamais des indices futurs."""
        values = [D(1), D(2), D(3), D(4), D(5), D(6), D(7)]
        full = ema(values, 3)

        for cut in range(1, len(values) + 1):
            assert ema(values[:cut], 3) == full[:cut]


class TestRsi:
    def test_exact_values(self) -> None:
        """period=2 sur [10,11,10,11] : RSI = 50 puis 75 (calcul manuel)."""
        values = [D(10), D(11), D(10), D(11)]

        assert rsi(values, 2) == [None, None, D(50), D(75)]

    def test_monotonic_series_saturates(self) -> None:
        rising = [D(i) for i in range(1, 12)]
        falling = list(reversed(rising))

        assert rsi(rising, 3)[-1] == D(100)
        assert rsi(falling, 3)[-1] == D(0)

    def test_flat_series_is_neutral(self) -> None:
        assert rsi([D(5)] * 10, 3)[-1] == D(50)

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(values=price_series, period=st.integers(min_value=1, max_value=10))
    def test_bounded_between_0_and_100(self, values: list[Decimal], period: int) -> None:
        for value in rsi(values, period):
            if value is not None:
                assert D(0) <= value <= D(100)


class TestAtr:
    def test_exact_values(self) -> None:
        """period=2, TR constants = 2 : ATR = 2 partout apres warmup."""
        highs = [D(12), D(13), D(14)]
        lows = [D(10), D(11), D(12)]
        closes = [D(11), D(12), D(13)]

        assert true_ranges(highs, lows, closes) == [D(2), D(2), D(2)]
        assert atr(highs, lows, closes, 2) == [None, D(2), D(2)]

    def test_gap_uses_previous_close(self) -> None:
        """Un gap etend le TR jusqu'a la cloture precedente."""
        highs = [D(10), D(15)]
        lows = [D(9), D(14)]
        closes = [D("9.5"), D("14.5")]

        # TR[1] = max(15-14, |15-9.5|, |14-9.5|) = 5.5
        assert true_ranges(highs, lows, closes)[1] == D("5.5")

    def test_misaligned_series_refused(self) -> None:
        with pytest.raises(ValueError, match="longueurs differentes"):
            true_ranges([D(1)], [D(1), D(2)], [D(1)])

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(data=st.data(), period=st.integers(min_value=1, max_value=8))
    def test_never_negative(self, data: st.DataObject, period: int) -> None:
        closes = data.draw(price_series)
        highs = [c + D("0.01") for c in closes]
        lows = [c - D("0.01") for c in closes]

        for value in atr(highs, lows, closes, period):
            if value is not None:
                assert value >= 0


class TestBollinger:
    def test_constant_series_collapses(self) -> None:
        series = bollinger([D(5)] * 25, 20, D(2))

        assert series.middle[-1] == D(5)
        assert series.upper[-1] == D(5)
        assert series.lower[-1] == D(5)
        assert series.band_width[-1] == D(0)

    def test_known_deviation(self) -> None:
        """Sur 1..20 : moyenne 10.5, variance de population 33.25."""
        values = [D(i) for i in range(1, 21)]

        series = bollinger(values, 20, D(2))

        assert series.middle[-1] == D("10.5")
        assert series.upper[-1] - series.middle[-1] == D("33.25").sqrt() * 2

    @settings(max_examples=50, deadline=None, derandomize=True)
    @given(values=price_series)
    def test_band_ordering(self, values: list[Decimal]) -> None:
        series = bollinger(values, 5, D(2))

        for middle, upper, lower in zip(series.middle, series.upper, series.lower, strict=True):
            if middle is not None:
                assert upper is not None
                assert lower is not None
                assert lower <= middle <= upper


class TestPercentileRank:
    def test_inclusive_rank(self) -> None:
        history = [D(1), D(2), D(3), D(4)]

        assert percentile_rank(history, D(4)) == D(1)
        assert percentile_rank(history, D(1)) == D("0.25")

    def test_empty_history_refused(self) -> None:
        with pytest.raises(ValueError, match="historique vide"):
            percentile_rank([], D(1))
