"""Endpoints de sante, reutilisables par les futurs services (PLAN section 18).

    /health/live   : le processus est vivant, aucune dependance verifiee.
    /health/ready  : les dependances repondent.

Distinction importante pour un VPS : `live` ne doit jamais dependre de
PostgreSQL, sinon une base momentanement indisponible provoque le
redemarrage en boucle du conteneur au lieu de le laisser attendre.
"""

from fastapi import APIRouter, Request, Response, status

from domain.enums import HealthState
from domain.models import ComponentHealth, HealthStatus
from infrastructure.config import Settings, evaluate_trading_safety
from infrastructure.db import check_database
from infrastructure.metrics import dependency_up

router = APIRouter(prefix="/health", tags=["health"])


def _base_status(settings: Settings, state: HealthState) -> HealthStatus:
    safety = evaluate_trading_safety(settings)
    return HealthStatus(
        service=settings.service_name,
        state=state,
        version=settings.app_version,
        environment=settings.environment,
        demo_mode=settings.demo_mode,
        trading_mode=settings.trading_mode,
        trading_status=safety.status,
    )


@router.get("/live", response_model=HealthStatus, summary="Liveness")
async def liveness(request: Request) -> HealthStatus:
    """Le processus repond. Aucune dependance externe n'est sollicitee."""
    settings: Settings = request.app.state.settings
    return _base_status(settings, HealthState.UP)


@router.get("/ready", response_model=HealthStatus, summary="Readiness")
async def readiness(request: Request, response: Response) -> HealthStatus:
    """Verifie les dependances.

    - base injoignable            -> DOWN  + HTTP 503
    - base OK mais trading bloque -> DEGRADED + HTTP 200 (le service est
      servable ; le verrou de trading est une information, pas une panne)
    """
    settings: Settings = request.app.state.settings
    components: list[ComponentHealth] = []

    engine = getattr(request.app.state, "engine", None)
    if engine is None:
        components.append(
            ComponentHealth(
                name="postgresql",
                state=HealthState.DOWN,
                detail="moteur de base de donnees non initialise",
            )
        )
    else:
        components.append(
            await check_database(engine, timeout_seconds=settings.health_check_timeout_seconds)
        )

    for component in components:
        dependency_up.labels(service=settings.service_name, dependency=component.name).set(
            1 if component.state is HealthState.UP else 0
        )

    safety = evaluate_trading_safety(settings)
    if any(component.state is HealthState.DOWN for component in components):
        state = HealthState.DOWN
    elif not safety.is_enabled:
        state = HealthState.DEGRADED
    else:
        state = HealthState.UP

    if state is HealthState.DOWN:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return _base_status(settings, state).model_copy(update={"components": components})
