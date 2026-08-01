"""Risk Engine : le composant le plus strict du systeme (PLAN section 45).

Aucun LLM, aucun override, aucune horloge murale. Le moteur ne cree pas
d'opportunite et ne choisit pas de direction : il verifie les regles
deterministes du document de money management et repond APPROVED / REJECTED
(MASTER section 1.2).
"""

from engines.risk.classifier import classify_risk_pct, combined_quality_score
from engines.risk.config import DEFAULT_CONFIG, RiskEngineConfig
from engines.risk.evaluate import APPROVED_REASON, CODE_TO_RULE, evaluate_trade
from engines.risk.positions import (
    APPROVED_CLOSURE,
    APPROVED_MODIFICATION,
    evaluate_closure,
    evaluate_modification,
)
from engines.risk.rules import RULES, RiskRule, rule
from engines.risk.sizing import calculate_position_size, stop_modification_allowed
from engines.risk.state import (
    business_date_for,
    engage_kill_switch,
    register_order_cancelled,
    register_order_filled,
    register_order_placed,
    register_position_closed,
    release_kill_switch,
    remaining_budget,
    remaining_budget_pct,
    reset_instant_for,
    resolve_lock,
    start_business_day,
)
from engines.risk.versions import ALGORITHM_VERSIONS, RISK_ENGINE_VERSION

__all__ = [
    "ALGORITHM_VERSIONS",
    "APPROVED_CLOSURE",
    "APPROVED_MODIFICATION",
    "APPROVED_REASON",
    "CODE_TO_RULE",
    "DEFAULT_CONFIG",
    "RISK_ENGINE_VERSION",
    "RULES",
    "RiskEngineConfig",
    "RiskRule",
    "business_date_for",
    "calculate_position_size",
    "classify_risk_pct",
    "combined_quality_score",
    "engage_kill_switch",
    "evaluate_closure",
    "evaluate_modification",
    "evaluate_trade",
    "register_order_cancelled",
    "register_order_filled",
    "register_order_placed",
    "register_position_closed",
    "release_kill_switch",
    "remaining_budget",
    "remaining_budget_pct",
    "reset_instant_for",
    "resolve_lock",
    "rule",
    "start_business_day",
    "stop_modification_allowed",
]
