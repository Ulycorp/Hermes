"""Middlewares HTTP : correlation, journalisation, metriques."""

import time
from collections.abc import Awaitable, Callable
from uuid import uuid4

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from infrastructure.logging import bind_log_context, clear_log_context, get_logger
from infrastructure.metrics import http_request_duration_seconds, http_requests_total

CORRELATION_HEADER = "X-Correlation-ID"

_logger = get_logger("http")

RequestHandler = Callable[[Request], Awaitable[Response]]


class CorrelationMiddleware(BaseHTTPMiddleware):
    """Propage un `correlation_id` sur toute la duree de la requete.

    Reprend l'identifiant fourni par l'appelant s'il existe, sinon en genere
    un. Il est renvoye dans la reponse pour que l'appelant puisse relier ses
    propres traces (PLAN section 4).
    """

    async def dispatch(self, request: Request, call_next: RequestHandler) -> Response:
        correlation_id = request.headers.get(CORRELATION_HEADER) or str(uuid4())
        clear_log_context()
        bind_log_context(correlation_id=correlation_id)
        try:
            response = await call_next(request)
        finally:
            clear_log_context()
        response.headers[CORRELATION_HEADER] = correlation_id
        return response


class ObservabilityMiddleware(BaseHTTPMiddleware):
    """Journalise et mesure chaque requete.

    Le label `path` utilise le motif de route (`/health/{x}`) et non l'URL
    brute, afin de ne pas faire exploser la cardinalite des metriques.
    """

    def __init__(self, app: Callable[..., Awaitable[None]], service: str) -> None:
        super().__init__(app)
        self._service = service

    async def dispatch(self, request: Request, call_next: RequestHandler) -> Response:
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            duration = time.perf_counter() - started
            self._record(request, status_code=500, duration=duration)
            _logger.exception(
                "requete en echec",
                method=request.method,
                path=_route_pattern(request),
                duration_ms=round(duration * 1000, 3),
            )
            raise

        duration = time.perf_counter() - started
        self._record(request, status_code=response.status_code, duration=duration)
        _logger.info(
            "requete traitee",
            method=request.method,
            path=_route_pattern(request),
            status=response.status_code,
            duration_ms=round(duration * 1000, 3),
        )
        return response

    def _record(self, request: Request, *, status_code: int, duration: float) -> None:
        path = _route_pattern(request)
        http_requests_total.labels(
            service=self._service,
            method=request.method,
            path=path,
            status=str(status_code),
        ).inc()
        http_request_duration_seconds.labels(
            service=self._service, method=request.method, path=path
        ).observe(duration)


def _route_pattern(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return str(path) if path else "unmatched"
