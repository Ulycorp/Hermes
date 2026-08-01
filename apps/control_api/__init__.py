"""Control API : supervision en lecture, actions auditees (PLAN sections 116-119).

L'enrichissement day trading y ajoute les dix-sept vues de routine (plan
§18.1), les alertes critiques (§18.3) et quatre actions humaines
restrictives (§18.4). L'alerting reste une fonction pure : il ne depend pas
d'Hermes.
"""

from apps.control_api.alerts import (
    Alert,
    AlertInputs,
    critical_only,
    evaluate_alerts,
)
from apps.control_api.context import (
    RELEASE_PHRASE,
    SOURCE_UNAVAILABLE,
    AlertObserver,
    AuditSink,
    ControlContext,
    RoutineControlPort,
    RoutineReadPort,
)
from apps.control_api.main import create_app
from apps.control_api.routes import (
    ActionRequest,
    ActionResult,
    IncidentAckRequest,
    KillSwitchRequest,
    NoTradeDayRequest,
    PairDisableRequest,
    SessionPauseRequest,
    router,
)

__all__ = [
    "RELEASE_PHRASE",
    "SOURCE_UNAVAILABLE",
    "ActionRequest",
    "ActionResult",
    "Alert",
    "AlertInputs",
    "AlertObserver",
    "AuditSink",
    "ControlContext",
    "IncidentAckRequest",
    "KillSwitchRequest",
    "NoTradeDayRequest",
    "PairDisableRequest",
    "RoutineControlPort",
    "RoutineReadPort",
    "SessionPauseRequest",
    "create_app",
    "critical_only",
    "evaluate_alerts",
    "router",
]
