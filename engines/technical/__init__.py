"""Technical Engine : service de calcul entierement deterministe (phase 2).

Il calcule (MASTER section 11) ; il ne raisonne pas et ne decide pas.
Aucun LLM, aucune horloge murale, aucun etat cache : memes entrees + meme
configuration = memes sorties.

La couche intraday du plan d'enrichissement (etape 8) s'ajoute aux piliers
existants sans les remplacer : Quality Score decorrele, hard gate de regime de
range, filtre de stop en ATR(H1), pression temporelle issue du calendrier, et
pouvoir de M15 rendu executable.
"""

from engines.technical.candlesticks import detect_last, detect_patterns_at
from engines.technical.config import (
    DEFAULT_CONFIG,
    INTRADAY_TIMEFRAMES,
    M15_ALLOWED_CAPABILITIES,
    M15_CAPABILITIES,
    M15_FORBIDDEN_CAPABILITIES,
    QUALITY_COMPONENT_ITEMS,
    QUALITY_ITEMS,
    STOP_ATR_H1_BAND_MAX,
    STOP_ATR_H1_BAND_MIN,
    BollingerWidthConfig,
    M15Capability,
    PatternConfig,
    QualityConfig,
    RangeRegimeConfig,
    StopDistanceConfig,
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
from engines.technical.intraday_context import (
    evaluate_stop_distance,
    m15_is_allowed_to,
    require_m15_allowed,
    time_pressure,
)
from engines.technical.metrics import price_extension_ratio, reward_risk_ratio
from engines.technical.quality import QualityInputs, score_quality
from engines.technical.regime import (
    NEUTRAL_DOW_REGIMES,
    assess_range_regime,
    band_width_percentile,
    bollinger_band_width,
)
from engines.technical.rules import HARD_GATES, RULES, TechnicalRule
from engines.technical.sensitivity import PlateauVerdict, check_parameter_plateau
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
    "INTRADAY_TIMEFRAMES",
    "M15_ALLOWED_CAPABILITIES",
    "M15_CAPABILITIES",
    "M15_FORBIDDEN_CAPABILITIES",
    "NEUTRAL_DOW_REGIMES",
    "QUALITY_COMPONENT_ITEMS",
    "QUALITY_ITEMS",
    "RULES",
    "STOP_ATR_H1_BAND_MAX",
    "STOP_ATR_H1_BAND_MIN",
    "BollingerSeries",
    "BollingerWidthConfig",
    "M15Capability",
    "PatternConfig",
    "PlateauVerdict",
    "QualityConfig",
    "QualityInputs",
    "RangeRegimeConfig",
    "StopDistanceConfig",
    "SwingConfig",
    "TechnicalEngineConfig",
    "TechnicalRule",
    "VolatilityConfig",
    "analyse_dow",
    "assess_range_regime",
    "assess_volatility",
    "atr",
    "band_width_percentile",
    "bollinger",
    "bollinger_band_width",
    "build_snapshot",
    "build_timeframe_technicals",
    "check_parameter_plateau",
    "classify_percentile",
    "detect_last",
    "detect_patterns_at",
    "detect_swings",
    "ema",
    "evaluate_confirmation",
    "evaluate_stop_distance",
    "m15_is_allowed_to",
    "percentile_rank",
    "prepare_series",
    "price_extension_ratio",
    "require_m15_allowed",
    "reward_risk_ratio",
    "rsi",
    "score_quality",
    "sma",
    "time_pressure",
    "true_ranges",
]
