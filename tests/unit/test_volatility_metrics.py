"""Volatilite, extension de prix et R/R (PLAN sections 30-31)."""

from decimal import Decimal

import pytest

from domain.enums import VolatilityState
from engines.technical.config import VolatilityConfig
from engines.technical.metrics import price_extension_ratio, reward_risk_ratio
from engines.technical.volatility import assess_volatility, classify_percentile

D = Decimal
CONFIG = VolatilityConfig(window=10, min_samples=5)


class TestClassifyPercentile:
    @pytest.mark.parametrize(
        ("percentile", "expected"),
        [
            (D("0.10"), VolatilityState.LOW),
            (D("0.25"), VolatilityState.LOW),  # borne incluse
            (D("0.26"), VolatilityState.NORMAL),
            (D("0.74"), VolatilityState.NORMAL),
            (D("0.75"), VolatilityState.HIGH),  # borne incluse
            (D("0.94"), VolatilityState.HIGH),
            (D("0.95"), VolatilityState.EXTREME),  # borne incluse
            (D("1"), VolatilityState.EXTREME),
        ],
    )
    def test_thresholds(self, percentile: Decimal, expected: VolatilityState) -> None:
        assert classify_percentile(percentile, VolatilityConfig()) is expected

    def test_incoherent_thresholds_refused(self) -> None:
        with pytest.raises(ValueError, match="seuils de volatilite incoherents"):
            VolatilityConfig(low_threshold=D("0.8"), high_threshold=D("0.5"))


class TestAssessVolatility:
    def test_spike_is_extreme_with_raw_percentile(self) -> None:
        series: list[Decimal | None] = [None, *([D("0.001")] * 9), D("0.008")]

        assessment = assess_volatility(series, config=CONFIG)

        assert assessment is not None
        assert assessment.atr == D("0.008")
        assert assessment.percentile == D(1)  # percentile brut conserve
        assert assessment.state is VolatilityState.EXTREME
        assert assessment.sample_size == 10

    def test_calm_market_is_low(self) -> None:
        values = [D("0.005")] * 9 + [D("0.001")]
        series: list[Decimal | None] = list(values)

        assessment = assess_volatility(series, config=CONFIG)

        assert assessment is not None
        assert assessment.percentile == D("0.1")
        assert assessment.state is VolatilityState.LOW

    def test_insufficient_history_keeps_atr_without_state(self) -> None:
        series: list[Decimal | None] = [None, None, D("0.002"), D("0.003")]

        assessment = assess_volatility(series, config=CONFIG)

        assert assessment is not None
        assert assessment.atr == D("0.003")
        assert assessment.percentile is None
        assert assessment.state is None

    def test_no_atr_at_all(self) -> None:
        assert assess_volatility([None, None], config=CONFIG) is None

    def test_window_excludes_older_values(self) -> None:
        """Seule la fenetre glissante compte : un passe lointain n'influe plus."""
        old = [D("0.010")] * 20  # tres volatil, hors fenetre
        recent = [D("0.001")] * 9 + [D("0.002")]
        series: list[Decimal | None] = [*old, *recent]

        assessment = assess_volatility(series, config=CONFIG)

        assert assessment is not None
        assert assessment.percentile == D(1)
        assert assessment.state is VolatilityState.EXTREME


class TestPriceExtension:
    def test_signed_ratio(self) -> None:
        assert price_extension_ratio(D("1.10"), D("1.08"), D("0.01")) == D(2)
        assert price_extension_ratio(D("1.06"), D("1.08"), D("0.01")) == D(-2)

    def test_zero_atr_refused(self) -> None:
        with pytest.raises(ValueError, match="ATR invalide"):
            price_extension_ratio(D(1), D(1), D(0))


class TestRewardRisk:
    def test_documented_example(self) -> None:
        """Exemple des documents : 1.0820 / 1.0770 / 1.0920 -> R/R = 2."""
        assert reward_risk_ratio(D("1.0820"), D("1.0770"), D("1.0920")) == D(2)

    def test_short_setup(self) -> None:
        assert reward_risk_ratio(D("1.0800"), D("1.0850"), D("1.0700")) == D(2)

    @pytest.mark.parametrize(
        ("entry", "stop", "target"),
        [
            ("1.08", "1.08", "1.10"),  # stop = entree
            ("1.08", "1.07", "1.08"),  # target = entree
            ("1.08", "1.07", "1.06"),  # stop et target du meme cote
            ("1.08", "1.09", "1.10"),
        ],
    )
    def test_incoherent_geometry_refused(self, entry: str, stop: str, target: str) -> None:
        with pytest.raises(ValueError, match="R/R impossible"):
            reward_risk_ratio(D(entry), D(stop), D(target))
