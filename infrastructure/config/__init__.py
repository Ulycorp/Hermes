"""Configuration et controles de securite au demarrage."""

from infrastructure.config.safety import LIVE_CONFIRMATION_PHRASE, evaluate_trading_safety
from infrastructure.config.settings import Settings, get_settings
from infrastructure.config.strategy import (
    DEFAULT_STRATEGY,
    FUNDAMENTAL_STRATEGY_VERSION,
    RETIRED_BEHAVIOURS,
    RISK_STRATEGY_VERSION,
    STRATEGY_NAME,
    STRATEGY_VERSION,
    TECHNICAL_STRATEGY_VERSION,
    StrategyConfig,
)

__all__ = [
    "DEFAULT_STRATEGY",
    "FUNDAMENTAL_STRATEGY_VERSION",
    "LIVE_CONFIRMATION_PHRASE",
    "RETIRED_BEHAVIOURS",
    "RISK_STRATEGY_VERSION",
    "STRATEGY_NAME",
    "STRATEGY_VERSION",
    "TECHNICAL_STRATEGY_VERSION",
    "Settings",
    "StrategyConfig",
    "evaluate_trading_safety",
    "get_settings",
]
