"""Technical Engine : service de calcul entierement deterministe (phase 2).

Il calcule (MASTER section 11) ; il ne raisonne pas et ne decide pas.
Aucun LLM, aucune horloge murale, aucun etat cache : memes entrees + meme
configuration = memes sorties.
"""

from engines.technical.candlesticks import detect_last, detect_patterns_at
from engines.technical.config import (
    DEFAULT_CONFIG,
    BollingerWidthConfig,
    PatternConfig,
    SwingConfig,
    TechnicalEngineConfig,
    VolatilityConfig,
)
from engines.technical.confirmation import evaluate_confirmation
from engines.technical.dow import analyse_dow
from engines.technical.indicators import (
    BollingerSeries,
    atr,
    bollinger,
    ema,
    percentile_rank,
    rsi,
    sma,
    true_ranges,
)
from engines.technical.metrics import price_extension_ratio, reward_risk_ratio
from engines.technical.rules import HARD_GATES, RULES, TechnicalRule
from engines.technical.series import prepare_series
from engines.technical.snapshot import build_snapshot, build_timeframe_technicals
from engines.technical.swings import detect_swings
from engines.technical.versions import ALGORITHM_VERSIONS, ENGINE_VERSION
from engines.technical.volatility import assess_volatility, classify_percentile

__all__ = [
    "ALGORITHM_VERSIONS",
    "DEFAULT_CONFIG",
    "ENGINE_VERSION",
    "HARD_GATES",
    "RULES",
    "BollingerSeries",
    "BollingerWidthConfig",
    "PatternConfig",
    "SwingConfig",
    "TechnicalEngineConfig",
    "TechnicalRule",
    "VolatilityConfig",
    "analyse_dow",
    "assess_volatility",
    "atr",
    "bollinger",
    "build_snapshot",
    "build_timeframe_technicals",
    "classify_percentile",
    "detect_last",
    "detect_patterns_at",
    "detect_swings",
    "ema",
    "evaluate_confirmation",
    "percentile_rank",
    "prepare_series",
    "price_extension_ratio",
    "reward_risk_ratio",
    "rsi",
    "sma",
    "true_ranges",
]
