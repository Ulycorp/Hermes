"""Assemblage du snapshot technique (PLAN section 32).

Fonction pure : (bougies, configuration, as_of) -> `TechnicalSnapshot`.
Memes entrees = memes sorties, octet pour octet (critere de sortie de la
phase 2, PLAN section 34). Aucune horloge murale, aucun etat cache.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime

from domain.enums import EmaAlignment, MomentumDirection, Timeframe
from domain.models import (
    BollingerBands,
    Candle,
    EmaSet,
    IndicatorValue,
    Pair,
    PatternSignal,
    PriceExtension,
    RsiIndicator,
    TechnicalSnapshot,
    TimeframeTechnicals,
)
from engines.technical.candlesticks import detect_last, detect_patterns_at
from engines.technical.config import TechnicalEngineConfig
from engines.technical.confirmation import evaluate_confirmation
from engines.technical.dow import analyse_dow
from engines.technical.indicators import atr, bollinger, ema, percentile_rank, rsi
from engines.technical.metrics import price_extension_ratio
from engines.technical.series import prepare_series
from engines.technical.swings import detect_swings
from engines.technical.versions import ENGINE_VERSION, algorithm_version
from engines.technical.volatility import assess_volatility

_INDICATORS_VERSION = algorithm_version("indicators")


def build_timeframe_technicals(
    candles: list[Candle],
    *,
    pair: Pair,
    timeframe: Timeframe,
    as_of: datetime,
    config: TechnicalEngineConfig,
) -> TimeframeTechnicals:
    """Vue technique d'un timeframe a partir de bougies brutes.

    La serie passe d'abord par `prepare_series` (barriere anti look-ahead +
    validation stricte), puis chaque module calcule sur les memes bougies.
    """
    series = prepare_series(candles, pair=pair, timeframe=timeframe, as_of=as_of)
    warnings: list[str] = []

    if not series:
        return TimeframeTechnicals(timeframe=timeframe, candle_count=0, warnings=["NO_DATA"])

    closes = [c.close.value for c in series]
    highs = [c.high.value for c in series]
    lows = [c.low.value for c in series]
    last = series[-1]

    # --- EMA + alignement (strategie section 8) --------------------------
    p20, p50, p200 = config.ema_periods
    ema_last = {
        p20: ema(closes, p20)[-1],
        p50: ema(closes, p50)[-1],
        p200: ema(closes, p200)[-1],
    }
    alignment: EmaAlignment | None = None
    e20, e50, e200 = ema_last[p20], ema_last[p50], ema_last[p200]
    if e20 is not None and e50 is not None and e200 is not None:
        if closes[-1] > e20 > e50 > e200:
            alignment = EmaAlignment.BULLISH_STACK
        elif closes[-1] < e20 < e50 < e200:
            alignment = EmaAlignment.BEARISH_STACK
        else:
            alignment = EmaAlignment.MIXED
    else:
        warnings.append(f"INSUFFICIENT_DATA_EMA{max(config.ema_periods)}")
    ema_set = EmaSet(
        ema20=e20,
        ema50=e50,
        ema200=e200,
        alignment=alignment,
        algorithm_version=_INDICATORS_VERSION,
    )

    # --- ATR + volatilite (PLAN section 30) ------------------------------
    atr_series = atr(highs, lows, closes, config.atr_period)
    atr_last = atr_series[-1]
    atr_value: IndicatorValue | None = None
    if atr_last is not None:
        atr_value = IndicatorValue(
            name="ATR",
            period=config.atr_period,
            value=atr_last,
            algorithm_version=_INDICATORS_VERSION,
        )
    else:
        warnings.append("INSUFFICIENT_DATA_ATR")
    volatility = assess_volatility(atr_series, config=config.volatility)
    if volatility is not None and volatility.percentile is None:
        warnings.append("INSUFFICIENT_HISTORY_VOLATILITY_PERCENTILE")

    # --- RSI -------------------------------------------------------------
    rsi_series = rsi(closes, config.rsi_period)
    rsi_value: RsiIndicator | None = None
    if rsi_series[-1] is not None:
        direction: MomentumDirection | None = None
        previous_rsi = rsi_series[-2] if len(rsi_series) >= 2 else None
        current_rsi = rsi_series[-1]
        if previous_rsi is not None and current_rsi is not None:
            if current_rsi > previous_rsi:
                direction = MomentumDirection.RISING
            elif current_rsi < previous_rsi:
                direction = MomentumDirection.FALLING
            else:
                direction = MomentumDirection.FLAT
        rsi_value = RsiIndicator(
            period=config.rsi_period,
            value=rsi_series[-1],
            direction=direction,
            algorithm_version=_INDICATORS_VERSION,
        )
    else:
        warnings.append("INSUFFICIENT_DATA_RSI")

    # --- Bollinger + compression (strategie section 11) ------------------
    boll = bollinger(closes, config.bollinger_period, config.bollinger_stddev)
    bands: BollingerBands | None = None
    middle, upper, lower, width = (
        boll.middle[-1],
        boll.upper[-1],
        boll.lower[-1],
        boll.band_width[-1],
    )
    if middle is not None and upper is not None and lower is not None and width is not None:
        width_history = [w for w in boll.band_width if w is not None]
        window = width_history[-config.bollinger_width.window :]
        width_percentile = None
        squeeze: bool | None = None
        if len(window) >= config.bollinger_width.min_samples:
            width_percentile = percentile_rank(window, width)
            squeeze = width_percentile <= config.bollinger_width.squeeze_percentile
        else:
            warnings.append("INSUFFICIENT_HISTORY_BANDWIDTH_PERCENTILE")
        bands = BollingerBands(
            period=config.bollinger_period,
            stddev_multiplier=config.bollinger_stddev,
            middle=middle,
            upper=upper,
            lower=lower,
            band_width=width,
            band_width_percentile=width_percentile,
            squeeze=squeeze,
            algorithm_version=_INDICATORS_VERSION,
        )
    else:
        warnings.append("INSUFFICIENT_DATA_BOLLINGER")

    # --- Swings + Dow (PLAN sections 26-27) ------------------------------
    all_swings = detect_swings(series, config=config.swing, atr_values=atr_series)
    dow = analyse_dow(all_swings, sequence_length=config.dow_sequence_length)

    # --- Figures de chandeliers + signal en attente (sections 28-29) -----
    patterns = detect_last(series, config=config.patterns)
    signal: PatternSignal | None = None
    if len(series) >= 2:
        previous_patterns = detect_patterns_at(series, len(series) - 2, config=config.patterns)
        if previous_patterns:
            strongest = max(previous_patterns, key=lambda p: p.strength)
            signal = PatternSignal(
                pattern=strongest,
                confirmation=evaluate_confirmation(
                    strongest,
                    last,
                    zone=None,  # zones reelles en phase 3 (Zone Engine)
                    require_break_of_signal_extreme=(config.require_break_of_signal_extreme),
                ),
            )

    # --- Extension de prix (PLAN section 31) -----------------------------
    extensions: list[PriceExtension] = []
    if atr_last is not None and atr_last > 0:
        for name, reference in (("EMA20", e20), ("EMA50", e50)):
            if reference is None:
                continue
            extensions.append(
                PriceExtension(
                    reference_name=name,
                    reference=reference,
                    atr=atr_last,
                    ratio=price_extension_ratio(closes[-1], reference, atr_last),
                )
            )

    return TimeframeTechnicals(
        timeframe=timeframe,
        candle_count=len(series),
        data_from=series[0].open_time,
        data_as_of=last.close_time,
        last_close=last.close,
        ema=ema_set,
        atr=atr_value,
        volatility=volatility,
        rsi=rsi_value,
        bollinger=bands,
        swings=all_swings[-config.snapshot_max_swings :],
        dow=dow,
        patterns=patterns,
        signal=signal,
        extensions=extensions,
        warnings=warnings,
    )


def build_snapshot(
    pair: Pair,
    as_of: datetime,
    series_by_timeframe: Mapping[Timeframe, Sequence[Candle]],
    *,
    config: TechnicalEngineConfig,
) -> TechnicalSnapshot:
    """Snapshot multi-timeframes (PLAN section 32).

    L'ordre d'affichage suit `config.snapshot_timeframes` (du timeframe
    superieur vers l'inferieur) ; les timeframes fournis hors de cette liste
    sont ajoutes ensuite, du plus long au plus court.
    """
    ordered = [tf for tf in config.snapshot_timeframes if tf in series_by_timeframe]
    ordered += sorted(
        (tf for tf in series_by_timeframe if tf not in config.snapshot_timeframes),
        key=lambda tf: tf.duration,
        reverse=True,
    )

    timeframes: dict[Timeframe, TimeframeTechnicals] = {}
    warnings: list[str] = []
    for timeframe in ordered:
        view = build_timeframe_technicals(
            list(series_by_timeframe[timeframe]),
            pair=pair,
            timeframe=timeframe,
            as_of=as_of,
            config=config,
        )
        timeframes[timeframe] = view
        if view.candle_count == 0:
            warnings.append(f"NO_DATA_{timeframe.value}")

    return TechnicalSnapshot(
        pair=pair,
        as_of=as_of,
        engine_version=ENGINE_VERSION,
        config_fingerprint=config.fingerprint(),
        timeframes=timeframes,
        warnings=warnings,
    )
