"""Zone Engine - service de zones multi-timeframes (phase 3).

Service en lecture seule (MASTER section 38 : « zones reproductibles et
exploitables par API/MCP »). Aucun LLM, aucune ecriture broker, aucune
decision : il calcule ou se trouvent les zones et ce qui bloque un objectif.
"""

from fastapi import FastAPI

from apps.common import build_service_app
from apps.zone_engine.routes import router as zones_router
from engines.technical import TechnicalEngineConfig
from engines.zones import ZoneEngineConfig
from infrastructure.config import Settings


def create_app(
    settings: Settings | None = None,
    *,
    zone_config: ZoneEngineConfig | None = None,
    technical_config: TechnicalEngineConfig | None = None,
) -> FastAPI:
    """Fabrique l'application. Les tests injectent configuration et depot."""
    app = build_service_app(
        settings,
        default_service_name="zone-engine",
        title="hermes-forex zone-engine",
        summary="Zones multi-timeframes deterministes et analyse d'obstacles",
        routers=(zones_router,),
    )
    app.state.zone_config = zone_config or ZoneEngineConfig()
    app.state.technical_config = technical_config or TechnicalEngineConfig()
    return app


app = create_app()
