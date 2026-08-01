"""Risk Engine : le composant le plus strict du systeme (PLAN section 45).

Aucun LLM, aucun override, aucune horloge murale. Le moteur ne cree pas
d'opportunite et ne choisit pas de direction : il verifie les regles
deterministes du document de money management et repond APPROVED / REJECTED
(MASTER section 1.2).

L'enrichissement day trading (plan §11) y ajoute quatre couches, toutes
deterministes : la journee logique du calendrier, les crans et plafonds du
risque final, le regulateur statistique, et les onze controles de session.
"""

from engines.risk.classifier import classify_risk_pct, combined_quality_score
from engines.risk.config import (
    DEFAULT_CONFIG,
    REGULATOR_MULTIPLIERS,
    RiskEngineConfig,
)
from engines.risk.evaluate import APPROVED_REASON, CODE_TO_RULE, evaluate_trade
from engines.risk.gates import (
    AnalysisFacts,
    SessionGateContext,
    evaluate_session_gates,
    is_a_plus_setup_from,
)
from engines.risk.multipliers import (
    background_veto_cap,
    final_risk_pct,
    friday_step_down,
    session_cap,
    statistical_multiplier,
)
from engines.risk.positions import (
    APPROVED_CLOSURE,
    APPROVED_MODIFICATION,
    evaluate_closure,
    evaluate_modification,
)
from engines.risk.regulator import bootstrap_confidence_interval, evaluate_regulator
from engines.risk.rules import RULES, RiskRule, rule
from engines.risk.sizing import calculate_position_size, stop_modification_allowed
from engines.risk.state import (
    FLAT_VIOLATION,
    business_date_for,
    check_flat_compliance,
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
    "FLAT_VIOLATION",
    "REGULATOR_MULTIPLIERS",
    "RISK_ENGINE_VERSION",
    "RULES",
    "AnalysisFacts",
    "RiskEngineConfig",
    "RiskRule",
    "SessionGateContext",
    "background_veto_cap",
    "bootstrap_confidence_interval",
    "business_date_for",
    "calculate_position_size",
    "check_flat_compliance",
    "classify_risk_pct",
    "combined_quality_score",
    "engage_kill_switch",
    "evaluate_closure",
    "evaluate_modification",
    "evaluate_regulator",
    "evaluate_session_gates",
    "evaluate_trade",
    "final_risk_pct",
    "friday_step_down",
    "is_a_plus_setup_from",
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
    "session_cap",
    "start_business_day",
    "statistical_multiplier",
    "stop_modification_allowed",
]
