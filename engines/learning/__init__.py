"""Validation des apprentissages (PLAN §109-115, MASTER §48).

Machine a etats stricte : le systeme apprend, il ne se reecrit jamais.
"""

from engines.learning.lifecycle import (
    DEFAULT_MIN_FAVOURABLE_RATIO,
    DEFAULT_MIN_OBSERVATIONS,
    VALIDATION_STAGES,
    LearningConfig,
    TransitionResult,
    add_evidence,
    aggregate,
    bump_version,
    conclude,
    evaluate_walk_forward,
    promote_to_hypothesis,
    propose_strategy_version,
    record_run,
    start_testing,
    update_confidence,
)

__all__ = [
    "DEFAULT_MIN_FAVOURABLE_RATIO",
    "DEFAULT_MIN_OBSERVATIONS",
    "VALIDATION_STAGES",
    "LearningConfig",
    "TransitionResult",
    "add_evidence",
    "aggregate",
    "bump_version",
    "conclude",
    "evaluate_walk_forward",
    "promote_to_hypothesis",
    "propose_strategy_version",
    "record_run",
    "start_testing",
    "update_confidence",
]
