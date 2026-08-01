"""Bougie de confirmation (PLAN section 29, strategie section 13)."""

from decimal import Decimal

import pytest

from domain.enums import CandlePatternType, ConfirmationStatus, PatternDirection
from domain.models import PatternMatch, Price, PriceInterval
from engines.technical.confirmation import evaluate_confirmation
from tests.fixtures.candles import candle

D = Decimal

#: Figure haussiere de reference : enveloppe [9.35, 10.30], fin a l'index 1.
SIGNAL = PatternMatch(
    pattern=CandlePatternType.BULLISH_ENGULFING,
    direction=PatternDirection.BULLISH,
    strength=80,
    candle_open_times=[candle("1", "1", "1", "1", index=0).open_time],
    envelope_high=Price(D("10.30")),
    envelope_low=Price(D("9.35")),
    signal_close_time=candle("1", "1", "1", "1", index=1).close_time,
    algorithm_version="1.0.0",
)

ZONE = PriceInterval(low=Price(D("9.30")), high=Price(D("9.80")))


class TestBullishConfirmation:
    def test_confirmed(self) -> None:
        confirmation = candle("10.20", "10.60", "10.10", "10.50", index=2)

        result = evaluate_confirmation(SIGNAL, confirmation, zone=ZONE)

        assert result.status is ConfirmationStatus.CONFIRMED
        assert result.checks == {
            "closed_in_direction": True,
            "held_zone": True,
            "exceeded_signal_extreme": True,
            "not_invalidated": True,
        }
        assert result.reasons == []

    def test_bearish_close_without_destruction_is_unconfirmed(self) -> None:
        """La bougie suivante ne confirme pas mais ne detruit pas -> WAIT."""
        confirmation = candle("10.20", "10.25", "10.00", "10.05", index=2)

        result = evaluate_confirmation(SIGNAL, confirmation)

        assert result.status is ConfirmationStatus.UNCONFIRMED
        assert result.reasons == ["CLOSE_AGAINST_DIRECTION"]

    def test_close_below_envelope_is_rejected(self) -> None:
        confirmation = candle("10.20", "10.25", "9.10", "9.20", index=2)

        result = evaluate_confirmation(SIGNAL, confirmation)

        assert result.status is ConfirmationStatus.REJECTED
        assert result.reasons == ["PATTERN_INVALIDATED"]

    def test_close_below_zone_is_rejected(self) -> None:
        """Cloture haussiere mais sous la zone d'entree : these detruite."""
        tight_zone = PriceInterval(low=Price(D("10.00")), high=Price(D("10.40")))
        confirmation = candle("9.60", "9.90", "9.55", "9.80", index=2)

        result = evaluate_confirmation(SIGNAL, confirmation, zone=tight_zone)

        assert result.status is ConfirmationStatus.REJECTED
        assert result.reasons == ["ZONE_LOST"]

    def test_extreme_break_optional_by_default(self) -> None:
        """Cloture haussiere sous le sommet de la figure : suffit par defaut."""
        confirmation = candle("9.90", "10.20", "9.85", "10.10", index=2)

        result = evaluate_confirmation(SIGNAL, confirmation)

        assert result.status is ConfirmationStatus.CONFIRMED
        assert result.checks["exceeded_signal_extreme"] is False

    def test_extreme_break_required_by_config(self) -> None:
        confirmation = candle("9.90", "10.20", "9.85", "10.10", index=2)

        result = evaluate_confirmation(SIGNAL, confirmation, require_break_of_signal_extreme=True)

        assert result.status is ConfirmationStatus.UNCONFIRMED
        assert result.reasons == ["SIGNAL_EXTREME_NOT_EXCEEDED"]

    def test_zone_check_is_none_when_no_zone(self) -> None:
        confirmation = candle("10.20", "10.60", "10.10", "10.50", index=2)

        result = evaluate_confirmation(SIGNAL, confirmation)

        assert result.checks["held_zone"] is None


class TestBearishConfirmation:
    BEARISH_SIGNAL = SIGNAL.model_copy(
        update={
            "pattern": CandlePatternType.BEARISH_ENGULFING,
            "direction": PatternDirection.BEARISH,
        }
    )

    def test_confirmed(self) -> None:
        confirmation = candle("9.40", "9.50", "9.00", "9.10", index=2)

        result = evaluate_confirmation(self.BEARISH_SIGNAL, confirmation)

        assert result.status is ConfirmationStatus.CONFIRMED

    def test_close_above_envelope_is_rejected(self) -> None:
        confirmation = candle("10.20", "10.60", "10.10", "10.50", index=2)

        result = evaluate_confirmation(self.BEARISH_SIGNAL, confirmation)

        assert result.status is ConfirmationStatus.REJECTED


class TestCallErrors:
    def test_live_candle_refused(self) -> None:
        """Violation du principe « bougies cloturees uniquement » (PLAN §24)."""
        live = candle("10.20", "10.60", "10.10", "10.50", index=2, is_closed=False)

        with pytest.raises(ValueError, match="pas cloturee"):
            evaluate_confirmation(SIGNAL, live)

    def test_candle_before_signal_refused(self) -> None:
        earlier = candle("10.20", "10.60", "10.10", "10.50", index=0)

        with pytest.raises(ValueError, match="precede la fin de la figure"):
            evaluate_confirmation(SIGNAL, earlier)
