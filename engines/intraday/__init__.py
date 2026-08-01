"""Moteur intraday : carte des niveaux du jour et nouveaux setups (etape 9).

Entierement deterministe et sans etat : memes bougies + meme configuration =
meme carte. Aucun LLM, aucune base, aucune horloge murale — l'instant est
toujours un parametre.

Le moteur decrit ; il ne decide pas. Il dit ou sont les niveaux, ce que la
nuit leur a fait, quelle geometrie de setup est presente et quelle cible est
tenable avant le flat. TRADE, WAIT et NO_TRADE restent a Hermes, et le veto
au Risk Engine.

Toutes les heures passent par `TradingCalendarService` : aucune conversion
vers l'heure de Paris n'est faite ici.
"""

from engines.intraday.config import (
    DEFAULT_INTRADAY_CONFIG,
    DEFAULT_POOL_LEVELS,
    DEFAULT_PULLBACK_LEVELS,
    IntradayEngineConfig,
)
from engines.intraday.levels import (
    SOURCE,
    asia_range,
    asia_range_levels,
    build_intraday_map,
    liquidity_pools,
    overnight_zone_outcomes,
    previous_day_high_low,
    session_high_low,
)
from engines.intraday.series import (
    is_within_window,
    prepared,
    session_bounds,
    slice_between,
    window_bounds,
)
from engines.intraday.setups import (
    detect_asia_continuation,
    detect_asia_range_breakout_retest,
    detect_intraday_level_pullback,
    detect_sweep_reclaim,
)
from engines.intraday.stops import place_stop, pool_beyond, stop_buffer, stop_for
from engines.intraday.targets import candidate_targets, evaluate_target
from engines.intraday.versions import (
    ALGORITHM_VERSIONS,
    INTRADAY_ENGINE_VERSION,
    algorithm_version,
)
from engines.intraday.vwap import VWAP_UNAVAILABLE, session_vwap, typical_price

__all__ = [
    "ALGORITHM_VERSIONS",
    "DEFAULT_INTRADAY_CONFIG",
    "DEFAULT_POOL_LEVELS",
    "DEFAULT_PULLBACK_LEVELS",
    "INTRADAY_ENGINE_VERSION",
    "SOURCE",
    "VWAP_UNAVAILABLE",
    "IntradayEngineConfig",
    "algorithm_version",
    "asia_range",
    "asia_range_levels",
    "build_intraday_map",
    "candidate_targets",
    "detect_asia_continuation",
    "detect_asia_range_breakout_retest",
    "detect_intraday_level_pullback",
    "detect_sweep_reclaim",
    "evaluate_target",
    "is_within_window",
    "liquidity_pools",
    "overnight_zone_outcomes",
    "place_stop",
    "pool_beyond",
    "prepared",
    "previous_day_high_low",
    "session_bounds",
    "session_high_low",
    "session_vwap",
    "slice_between",
    "stop_buffer",
    "stop_for",
    "typical_price",
    "window_bounds",
]
