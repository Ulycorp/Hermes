"""Risk Engine - service de controle du risque (phase 4).

Le composant le plus strict du systeme (PLAN section 45) : aucun LLM, aucun
override. Il repond APPROVED / REJECTED et calcule la taille ; il ne cree
jamais d'opportunite et ne choisit jamais de direction (MASTER section 1.2).
"""

from fastapi import FastAPI

from apps.common import build_service_app
from apps.risk_engine.routes import router as risk_router
from engines.risk import RiskEngineConfig
from infrastructure.config import Settings


def create_app(
    settings: Settings | None = None,
    *,
    risk_config: RiskEngineConfig | None = None,
) -> FastAPI:
    """Fabrique l'application. Les tests injectent configuration et service."""
    app = build_service_app(
        settings,
        default_service_name="risk-engine",
        title="hermes-forex risk-engine",
        summary="Money management deterministe : veto absolu, sizing, verrous journaliers",
        routers=(risk_router,),
    )
    app.state.risk_config = risk_config or RiskEngineConfig()
    return app


app = create_app()
