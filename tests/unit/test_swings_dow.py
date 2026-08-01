"""Swings et structure Dow (PLAN sections 26-27, strategie section 4)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from domain.enums import DowRegime, SwingKind
from domain.models import Candle, Price, Swing
from engines.technical.config import SwingConfig
from engines.technical.dow import analyse_dow
from engines.technical.swings import detect_swings
from tests.fixtures.candles import candle, make_candles

D = Decimal


def swing(kind: SwingKind, price: str, *, index: int) -> Swing:
    base = datetime(2026, 1, 1, tzinfo=UTC)
    return Swing(
        kind=kind,
        at=base + timedelta(hours=index),
        price=Price(D(price)),
        prominence=D("0.01"),
        confirmed_at=base + timedelta(hours=index + 2),
    )


def hl(high: str, low: str, *, index: int) -> "Candle":
    """Bougie definie par ses extremes (corps strictement a l'interieur)."""
    return candle(
        str(D(low) + D("0.1")),
        high,
        low,
        str(D(high) - D("0.1")),
        index=index,
    )


#: Serie zigzag sans aucune egalite d'extremes :
#: swing HIGH attendu a l'indice 2, LOW a 4, HIGH a 7 (lookback 2).
ZIGZAG = [
    hl("1.0", "0.5", index=0),
    hl("2.0", "1.5", index=1),
    hl("3.0", "2.5", index=2),
    hl("2.2", "1.7", index=3),
    hl("1.2", "0.7", index=4),
    hl("2.1", "1.6", index=5),
    hl("2.9", "2.4", index=6),
    hl("4.0", "3.5", index=7),
    hl("3.1", "2.6", index=8),
    hl("2.2", "1.7", index=9),
]


class TestDetectSwings:
    def test_zigzag_produces_expected_swings(self) -> None:
        swings = detect_swings(ZIGZAG, config=SwingConfig(lookback=2))

        assert [(s.kind, s.price.value) for s in swings] == [
            (SwingKind.HIGH, D("3.0")),
            (SwingKind.LOW, D("0.7")),
            (SwingKind.HIGH, D("4.0")),
        ]

    def test_confirmed_at_is_close_of_nth_following_candle(self) -> None:
        """Le swing a l'indice i n'existe qu'a la cloture de la bougie i+N."""
        swings = detect_swings(ZIGZAG, config=SwingConfig(lookback=2))

        assert swings[0].at == ZIGZAG[2].open_time
        assert swings[0].confirmed_at == ZIGZAG[4].close_time
        assert swings[2].confirmed_at == ZIGZAG[9].close_time
        assert all(s.confirmed_at > s.at for s in swings)

    def test_tie_is_not_a_swing(self) -> None:
        """Egalite d'extremes : comparaisons strictes, aucun swing."""
        candles = [
            hl("1.0", "0.5", index=0),
            hl("2.0", "1.5", index=1),
            hl("2.0", "1.5", index=2),
            hl("1.0", "0.5", index=3),
        ]

        assert detect_swings(candles, config=SwingConfig(lookback=1)) == []

    def test_prominence_is_window_amplitude(self) -> None:
        swings = detect_swings(ZIGZAG[:5], config=SwingConfig(lookback=2))

        # Seul l'indice 2 est eligible : high 3.0, plus bas de fenetre 0.5.
        assert [(s.kind, s.prominence) for s in swings] == [(SwingKind.HIGH, D("2.5"))]

    def test_min_prominence_filter_drops_small_swings(self) -> None:
        atr_values: list[Decimal | None] = [D(100)] * len(ZIGZAG)

        filtered = detect_swings(
            ZIGZAG,
            config=SwingConfig(lookback=2, min_prominence_atr=D(1)),
            atr_values=atr_values,
        )

        # prominence ~2.5 / ATR 100 = 0.025 << 1 : tout est filtre.
        assert filtered == []

    def test_atr_distance_is_prominence_over_atr(self) -> None:
        atr_values: list[Decimal | None] = [D(5)] * 5

        swings = detect_swings(ZIGZAG[:5], config=SwingConfig(lookback=2), atr_values=atr_values)

        assert swings[0].atr_distance == D("2.5") / D(5)

    def test_active_filter_without_atr_drops_candidates(self) -> None:
        """Filtre actif + ATR indisponible : impossible de verifier -> ecarte."""
        atr_values: list[Decimal | None] = [None] * len(ZIGZAG)

        filtered = detect_swings(
            ZIGZAG,
            config=SwingConfig(lookback=2, min_prominence_atr=D("0.1")),
            atr_values=atr_values,
        )

        assert filtered == []

    def test_misaligned_atr_refused(self) -> None:
        candles = make_candles(["1", "2", "3"])

        with pytest.raises(ValueError, match="non alignee"):
            detect_swings(candles, config=SwingConfig(), atr_values=[None])

    @settings(max_examples=40, deadline=None, derandomize=True)
    @given(
        steps=st.lists(st.integers(min_value=-3, max_value=3), min_size=8, max_size=40),
        lookback=st.integers(min_value=1, max_value=3),
    )
    def test_no_lookahead_prefix_stability(self, steps: list[int], lookback: int) -> None:
        """Propriete centrale (PLAN section 34) : allonger la serie ne change
        jamais un swing deja confirme, et aucun swing n'est emis avant que sa
        bougie de confirmation soit cloturee."""
        closes = [D(500)]
        for step in steps:
            closes.append(closes[-1] + D(step))
        candles = make_candles([str(c) for c in closes], margins="0.1")
        config = SwingConfig(lookback=lookback)

        full = detect_swings(candles, config=config)
        for cut in range(1, len(candles) + 1):
            partial = detect_swings(candles[:cut], config=config)
            visible_horizon = candles[cut - 1].close_time
            expected = [s for s in full if s.confirmed_at <= visible_horizon]

            assert partial == expected


class TestDow:
    def test_bullish_structure(self) -> None:
        swings = [
            swing(SwingKind.HIGH, "10", index=0),
            swing(SwingKind.LOW, "8", index=1),
            swing(SwingKind.HIGH, "11", index=2),
            swing(SwingKind.LOW, "9", index=3),
        ]

        structure = analyse_dow(swings)

        assert structure.regime is DowRegime.BULLISH
        assert structure.sequence == ["HH", "HL"]
        assert structure.break_of_structure is False
        assert structure.last_high is not None
        assert structure.last_high.price.value == D(11)

    def test_bearish_structure(self) -> None:
        swings = [
            swing(SwingKind.HIGH, "11", index=0),
            swing(SwingKind.LOW, "9", index=1),
            swing(SwingKind.HIGH, "10", index=2),
            swing(SwingKind.LOW, "8", index=3),
        ]

        assert analyse_dow(swings).regime is DowRegime.BEARISH

    def test_insufficient_swings_is_unknown(self) -> None:
        swings = [
            swing(SwingKind.HIGH, "10", index=0),
            swing(SwingKind.LOW, "8", index=1),
            swing(SwingKind.HIGH, "11", index=2),
        ]

        assert analyse_dow(swings).regime is DowRegime.UNKNOWN

    def test_lower_low_after_bullish_is_transition_with_bos(self) -> None:
        """LL apres structure haussiere : transition + rupture de structure."""
        swings = [
            swing(SwingKind.HIGH, "10", index=0),
            swing(SwingKind.LOW, "8", index=1),
            swing(SwingKind.HIGH, "11", index=2),
            swing(SwingKind.LOW, "9", index=3),
            swing(SwingKind.LOW, "7", index=4),
        ]

        structure = analyse_dow(swings)

        assert structure.regime is DowRegime.TRANSITION
        assert structure.break_of_structure is True

    def test_lower_high_after_bullish_weakens_without_bos(self) -> None:
        """LH apres structure haussiere : affaiblissement, pas une rupture."""
        swings = [
            swing(SwingKind.HIGH, "10", index=0),
            swing(SwingKind.LOW, "8", index=1),
            swing(SwingKind.HIGH, "11", index=2),
            swing(SwingKind.LOW, "9", index=3),
            swing(SwingKind.HIGH, "10.5", index=4),
        ]

        structure = analyse_dow(swings)

        assert structure.regime is DowRegime.TRANSITION
        assert structure.break_of_structure is False

    def test_mixed_without_prior_regime_is_range(self) -> None:
        swings = [
            swing(SwingKind.HIGH, "10", index=0),
            swing(SwingKind.LOW, "8", index=1),
            swing(SwingKind.HIGH, "9.5", index=2),
            swing(SwingKind.LOW, "8.5", index=3),
        ]

        # LH + HL sans regime etabli auparavant -> RANGE.
        assert analyse_dow(swings).regime is DowRegime.RANGE

    def test_sequence_is_capped(self) -> None:
        swings = []
        price = 10
        for i in range(20):
            swings.append(swing(SwingKind.HIGH, str(price + i), index=2 * i))
            swings.append(swing(SwingKind.LOW, str(price - 2 + i), index=2 * i + 1))

        structure = analyse_dow(swings, sequence_length=6)

        assert len(structure.sequence) == 6
