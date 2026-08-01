"""Fabrique commune des services HTTP.

Tous les services du systeme (control-api, technical-engine, puis watcher,
scheduler...) partagent la meme ossature (PLAN section 144) : controle de
securite demo au demarrage, logs JSON, correlation, endpoints de sante,
metriques, arret propre. Cette fabrique est l'unique implementation de cette
ossature — un service ne la reimplemente jamais.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Response

from apps.common.health import router as health_router
from apps.common.middleware import CorrelationMiddleware, ObservabilityMiddleware
from domain.enums import TradingStatus
from infrastructure.config import Settings, evaluate_trading_safety, get_settings
from infrastructure.db import create_engine, create_session_factory
from infrastructure.logging import configure_logging, get_logger
from infrastructure.metrics import render_metrics, service_info, trading_enabled

_logger = get_logger("service")


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Demarrage et arret propre du service.

    Le controle de securite demo est evalue **avant** toute autre chose et
    journalise en CRITICAL s'il echoue (PLAN section 150).
    """
    settings: Settings = app.state.settings
    configure_logging(
        service=settings.service_name,
        level=settings.log_level,
        output=settings.log_format,
    )

    safety = evaluate_trading_safety(settings)
    app.state.trading_safety = safety
    trading_enabled.labels(
        service=settings.service_name,
        trading_mode=settings.trading_mode.value,
        broker_environment=settings.broker_environment.value,
    ).set(1 if safety.is_enabled else 0)

    if safety.status is TradingStatus.DISABLED:
        _logger.critical(
            "TRADING_DISABLED",
            reasons=safety.reasons,
            environment=settings.environment.value,
            broker_environment=settings.broker_environment.value,
        )
    else:
        _logger.info(
            "TRADING_ENABLED",
            trading_mode=settings.trading_mode.value,
            broker_writes_allowed=safety.broker_writes_allowed,
            broker_environment=settings.broker_environment.value,
        )

    engine = create_engine(settings)
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)

    service_info.labels(service=settings.service_name, environment=settings.environment.value).set(
        1
    )
    _logger.info(
        "service demarre",
        version=settings.app_version,
        environment=settings.environment.value,
        demo_mode=settings.demo_mode,
    )

    try:
        yield
    finally:
        await engine.dispose()
        service_info.labels(
            service=settings.service_name, environment=settings.environment.value
        ).set(0)
        _logger.info("service arrete")


def build_service_app(
    settings: Settings | None,
    *,
    default_service_name: str,
    title: str,
    summary: str,
    routers: tuple[APIRouter, ...] = (),
) -> FastAPI:
    """Construit un service complet (sante, metriques, identite, routers).

    Si `settings` ne nomme pas le service, `default_service_name` s'applique :
    chaque service connait ainsi son identite sans dependre de
    l'environnement.
    """
    resolved = settings or get_settings()
    if not resolved.service_name:
        resolved = resolved.model_copy(update={"service_name": default_service_name})

    app = FastAPI(
        title=title,
        version=resolved.app_version,
        summary=summary,
        lifespan=_lifespan,
    )
    app.state.settings = resolved

    app.add_middleware(ObservabilityMiddleware, service=resolved.service_name)
    app.add_middleware(CorrelationMiddleware)

    app.include_router(health_router)
    for router in routers:
        app.include_router(router)

    @app.get("/", tags=["service"], summary="Identite du service")
    async def service_identity() -> dict[str, str | bool]:
        safety = evaluate_trading_safety(resolved)
        return {
            "service": resolved.service_name,
            "version": resolved.app_version,
            "environment": resolved.environment.value,
            "demo_mode": resolved.demo_mode,
            "trading_mode": resolved.trading_mode.value,
            "broker_environment": resolved.broker_environment.value,
            "trading_status": safety.status.value,
        }

    @app.get("/metrics", tags=["observability"], summary="Metriques Prometheus")
    async def metrics() -> Response:
        body, content_type = render_metrics()
        return Response(content=body, media_type=content_type)

    return app
