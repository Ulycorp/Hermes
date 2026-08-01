"""Execution Gateway - unique ecriture broker du systeme (phase 5).

MASTER section 22 : « seul composant autorise a appeler les outils broker
d'ecriture ». Aucune requete n'aboutit sans jeton d'approbation valide emis
par le Risk Engine (MASTER section 9).

Le broker branche est le `MockBroker` : le connecteur demo reel attend
l'audit de la phase 0 (backlog P0-004).
"""

from fastapi import FastAPI

from apps.common import build_service_app
from apps.execution_gateway.routes import router as execution_router
from domain.models import Money
from engines.risk import RiskEngineConfig
from infrastructure.broker import BrokerAdapter, MockBroker
from infrastructure.config import Settings
from infrastructure.logging import get_logger

_logger = get_logger("execution-gateway")


def create_app(
    settings: Settings | None = None,
    *,
    broker: BrokerAdapter | None = None,
    risk_config: RiskEngineConfig | None = None,
) -> FastAPI:
    """Fabrique l'application. Les tests injectent broker et depots."""
    app = build_service_app(
        settings,
        default_service_name="execution-gateway",
        title="hermes-forex execution-gateway",
        summary="Execution controlee : jeton d'approbation, idempotence, reconciliation",
        routers=(execution_router,),
    )
    resolved: Settings = app.state.settings
    app.state.risk_config = risk_config or RiskEngineConfig()
    app.state.broker = broker or MockBroker(
        balance=Money(
            amount=resolved.risk_reference_equity,
            currency=resolved.risk_account_currency,
        )
    )
    if resolved.execution_signing_key is None:
        # Sans cle, aucune execution n'est possible (EXEC-018). Le service
        # demarre quand meme : il reste utile en lecture et refuse en clair.
        _logger.critical(
            "cle de signature absente : aucune execution ne sera autorisee",
            setting="HERMES_EXECUTION_SIGNING_KEY",
        )
    return app


app = create_app()
