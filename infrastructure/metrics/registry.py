"""Metriques Prometheus minimales (PLAN section 1 : metriques des la phase 1).

Le catalogue complet (wakeups Hermes, latence agents, taux de veto risk, PnL,
drawdown, slippage...) est defini en MASTER section 25 et sera enrichi au fil
des phases. La phase 1 n'expose que la sante du service et le trafic HTTP.
"""

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

#: Registre dedie : evite de dependre du registre global implicite et rend le
#: reset trivial dans les tests.
REGISTRY = CollectorRegistry()

http_requests_total = Counter(
    "hermes_http_requests_total",
    "Nombre de requetes HTTP traitees.",
    labelnames=("service", "method", "path", "status"),
    registry=REGISTRY,
)

http_request_duration_seconds = Histogram(
    "hermes_http_request_duration_seconds",
    "Duree des requetes HTTP.",
    labelnames=("service", "method", "path"),
    registry=REGISTRY,
)

service_info = Gauge(
    "hermes_service_up",
    "1 si le service a demarre correctement.",
    labelnames=("service", "environment"),
    registry=REGISTRY,
)

trading_enabled = Gauge(
    "hermes_trading_enabled",
    "1 si le controle de securite autorise le trading, 0 si TRADING_DISABLED.",
    labelnames=("service", "trading_mode", "broker_environment"),
    registry=REGISTRY,
)

dependency_up = Gauge(
    "hermes_dependency_up",
    "1 si la dependance repond, 0 sinon.",
    labelnames=("service", "dependency"),
    registry=REGISTRY,
)

# -- MCP (PLAN section 135 : « MCP error rate » dans les metriques burn-in) --

mcp_tool_calls_total = Counter(
    "hermes_mcp_tool_calls_total",
    "Appels d'outils MCP, par issue (OK, DENIED, INVALID, ERROR).",
    labelnames=("server", "tool", "role", "outcome"),
    registry=REGISTRY,
)

mcp_tool_duration_seconds = Histogram(
    "hermes_mcp_tool_duration_seconds",
    "Duree des appels d'outils MCP.",
    labelnames=("server", "tool"),
    registry=REGISTRY,
)

# -- Watcher et Event Bus (PLAN section 135 : metriques de burn-in) ---------

watcher_cycle_seconds = Histogram(
    "hermes_watcher_cycle_seconds",
    "Duree d'un tour de surveillance.",
    registry=REGISTRY,
)

watcher_conditions = Gauge(
    "hermes_watcher_conditions",
    "Nombre de conditions de surveillance, par etat.",
    labelnames=("state",),
    registry=REGISTRY,
)

watcher_events_total = Counter(
    "hermes_watcher_events_total",
    "Evenements emis par le Watcher (published ou duplicate).",
    labelnames=("event_type", "outcome"),
    registry=REGISTRY,
)

events_processed_total = Counter(
    "hermes_events_processed_total",
    "Evenements consommes, par type, politique de routage et issue.",
    labelnames=("event_type", "policy", "outcome"),
    registry=REGISTRY,
)

events_backlog = Gauge(
    "hermes_events_backlog",
    "Evenements par statut dans l'outbox.",
    labelnames=("status",),
    registry=REGISTRY,
)

hermes_wakeups_total = Counter(
    "hermes_wakeups_total",
    "Reveils d'Hermes, par evenement declencheur et issue du cycle.",
    labelnames=("event_type", "outcome"),
    registry=REGISTRY,
)

# -- Positions et post-trade -----------------------------------------------

positions_open = Gauge(
    "hermes_positions_open",
    "Nombre de positions ouvertes suivies par le moniteur.",
    registry=REGISTRY,
)

position_r_multiple = Gauge(
    "hermes_position_r_multiple",
    "Progression courante d'une position, en multiples de R.",
    labelnames=("pair",),
    registry=REGISTRY,
)

post_trade_reports_total = Counter(
    "hermes_post_trade_reports_total",
    "Rapports post-trade produits, par issue du trade.",
    labelnames=("outcome",),
    registry=REGISTRY,
)


def render_metrics() -> tuple[bytes, str]:
    """Retourne le corps et le content-type de l'endpoint `/metrics`."""
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
