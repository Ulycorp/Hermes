"""Technical Engine - service de calcul technique deterministe (phase 2).

Service en lecture seule exposant les snapshots techniques (PLAN section 32).
Aucun LLM, aucune ecriture broker, aucune decision : il calcule.
"""

from fastapi import FastAPI

from apps.common import build_service_app
from apps.technical_engine.routes import router as technical_router
from engines.technical import TechnicalEngineConfig
from infrastructure.config import Settings


def create_app(
    settings: Settings | None = None,
    *,
    technical_config: TechnicalEngineConfig | None = None,
) -> FastAPI:
    """Fabrique l'application. Les tests injectent configuration et depot."""
    app = build_service_app(
        settings,
        default_service_name="technical-engine",
        title="hermes-forex technical-engine",
        summary="Calculs techniques deterministes (indicateurs, swings, Dow, patterns)",
        routers=(technical_router,),
    )
    app.state.technical_config = technical_config or TechnicalEngineConfig()
    return app


app = create_app()
