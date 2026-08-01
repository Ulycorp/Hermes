"""Snapshot technique : determinisme, barriere as_of, jeux fixes (PLAN §32-34)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from domain.enums import DowRegime, EmaAlignment, Timeframe, VolatilityState
from domain.models import Pair
from engines.technical import TechnicalEngineConfig, build_snapshot, build_timeframe_technicals
from engines.technical.series import prepare_series
from tests.fixtures.candles import (
    START,
    atr_spike,
    bearish_trend,
    bollinger_squeeze,
    bullish_trend,
    candle,
    make_candles,
    range_market,
)

PAIR = Pair("EUR_USD")
CONFIG = TechnicalEngineConfig()
FAR_FUTURE = datetime(2030, 1, 1, tzinfo=UTC)


def view_of(candles: list, as_of: datetime = FAR_FUTURE):  # type: ignore[no-untyped-def]
    return build_timeframe_technicals(
        candles, pair=PAIR, timeframe=Timeframe.H1, as_of=as_of, config=CONFIG
    )


class TestExitCriterion:
    """PLAN section 34 : memes entrees = memes sorties, sans look-ahead."""

    def test_snapshot_is_byte_identical_across_runs(self) -> None:
        series = {
            Timeframe.H1: bullish_trend(),
            Timeframe.H4: range_market(timeframe=Timeframe.H4),
        }

        first = build_snapshot(PAIR, FAR_FUTURE, series, config=CONFIG)
        second = build_snapshot(PAIR, FAR_FUTURE, series, config=CONFIG)

        assert first.model_dump_json() == second.model_dump_json()

    def test_as_of_is_a_lookahead_barrier(self) -> None:
        """Une bougie cloturee apres as_of n'influence jamais le resultat."""
        candles = bullish_trend(120)
        horizon = candles[79].close_time

        with_future = build_timeframe_technicals(
            candles, pair=PAIR, timeframe=Timeframe.H1, as_of=horizon, config=CONFIG
        )
        without_future = build_timeframe_technicals(
            candles[:80], pair=PAIR, timeframe=Timeframe.H1, as_of=horizon, config=CONFIG
        )

        assert with_future.model_dump_json() == without_future.model_dump_json()
        assert with_future.candle_count == 80
        assert with_future.data_as_of == horizon

    def test_live_candle_is_ignored(self) -> None:
        closed = make_candles(["1.10", "1.11", "1.12"])
        live = candle("1.12", "1.15", "1.11", "1.14", index=3, is_closed=False)

        view = view_of([*closed, live])

        assert view.candle_count == 3


class TestFixedDatasets:
    """Jeux imposes par PLAN section 33."""

    def test_bullish_trend(self) -> None:
        view = view_of(bullish_trend())

        assert view.dow is not None
        assert view.dow.regime is DowRegime.BULLISH
        assert view.ema is not None
        assert view.ema.alignment is EmaAlignment.BULLISH_STACK
        assert view.warnings == []

    def test_bearish_trend(self) -> None:
        view = view_of(bearish_trend())

        assert view.dow is not None
        assert view.dow.regime is DowRegime.BEARISH
        assert view.ema is not None
        assert view.ema.alignment is EmaAlignment.BEARISH_STACK

    def test_range_market(self) -> None:
        view = view_of(range_market())

        assert view.dow is not None
        assert view.dow.regime in {DowRegime.RANGE, DowRegime.TRANSITION}
        assert view.ema is not None
        assert view.ema.alignment is EmaAlignment.MIXED

    def test_atr_spike_is_high_or_extreme(self) -> None:
        view = view_of(atr_spike())

        assert view.volatility is not None
        assert view.volatility.state in {VolatilityState.HIGH, VolatilityState.EXTREME}
        assert view.volatility.percentile is not None

    def test_bollinger_squeeze_detected(self) -> None:
        view = view_of(bollinger_squeeze())

        assert view.bollinger is not None
        assert view.bollinger.squeeze is True
        assert view.bollinger.band_width_percentile is not None
        assert view.bollinger.band_width_percentile <= Decimal("0.15")


class TestDegradedInputs:
    def test_empty_series(self) -> None:
        view = view_of([])

        assert view.candle_count == 0
        assert view.warnings == ["NO_DATA"]
        assert view.ema is None
        assert view.dow is None

    def test_short_series_reports_explicit_warnings(self) -> None:
        view = view_of(make_candles(["1.10", "1.11", "1.12", "1.13"]))

        assert view.candle_count == 4
        assert "INSUFFICIENT_DATA_EMA200" in view.warnings
        assert "INSUFFICIENT_DATA_ATR" in view.warnings
        assert "INSUFFICIENT_DATA_RSI" in view.warnings
        assert "INSUFFICIENT_DATA_BOLLINGER" in view.warnings
        assert view.ema is not None
        assert view.ema.ema20 is None

    def test_extensions_present_when_atr_and_ema_available(self) -> None:
        view = view_of(bullish_trend())

        names = {extension.reference_name for extension in view.extensions}
        assert names == {"EMA20", "EMA50"}

    def test_snapshot_flags_empty_timeframes(self) -> None:
        series = {Timeframe.H1: bullish_trend(60), Timeframe.D1: []}

        snapshot = build_snapshot(PAIR, FAR_FUTURE, series, config=CONFIG)

        assert "NO_DATA_D1" in snapshot.warnings
        assert snapshot.timeframes[Timeframe.D1].candle_count == 0

    def test_fingerprint_tracks_configuration(self) -> None:
        custom = TechnicalEngineConfig(rsi_period=21)
        series = {Timeframe.H1: bullish_trend(60)}

        default_snapshot = build_snapshot(PAIR, FAR_FUTURE, series, config=CONFIG)
        custom_snapshot = build_snapshot(PAIR, FAR_FUTURE, series, config=custom)

        assert default_snapshot.config_fingerprint != custom_snapshot.config_fingerprint
        assert default_snapshot.config_fingerprint == CONFIG.fingerprint()


class TestPrepareSeries:
    def test_sorts_and_filters(self) -> None:
        candles = make_candles(["1.10", "1.11", "1.12"])

        prepared = prepare_series(
            list(reversed(candles)), pair=PAIR, timeframe=Timeframe.H1, as_of=FAR_FUTURE
        )

        assert prepared == candles

    def test_wrong_pair_refused(self) -> None:
        candles = make_candles(["1.10", "1.11"])

        with pytest.raises(ValueError, match="paire"):
            prepare_series(candles, pair=Pair("GBP_USD"), timeframe=Timeframe.H1, as_of=FAR_FUTURE)

    def test_duplicate_open_time_refused(self) -> None:
        first = candle("1.10", "1.11", "1.09", "1.10", index=0)
        duplicate = candle("1.10", "1.12", "1.09", "1.11", index=0)

        with pytest.raises(ValueError, match="duplique"):
            prepare_series([first, duplicate], pair=PAIR, timeframe=Timeframe.H1, as_of=FAR_FUTURE)

    def test_overlap_refused(self) -> None:
        h4 = candle("1.10", "1.11", "1.09", "1.10", index=0, timeframe=Timeframe.H4)
        overlapping = candle(
            "1.10",
            "1.11",
            "1.09",
            "1.10",
            index=0,
            timeframe=Timeframe.H4,
            start=START + timedelta(hours=2),
        )

        with pytest.raises(ValueError, match="chevauchement"):
            prepare_series([h4, overlapping], pair=PAIR, timeframe=Timeframe.H4, as_of=FAR_FUTURE)
