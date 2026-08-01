"""Endpoints du service control-api (PLAN section 18).

Ces tests parlent a l'application via ASGI, sans serveur ni base reelle : ils
verifient le contrat HTTP et le comportement en cas de dependance absente.
"""

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from apps.common import CORRELATION_HEADER
from apps.control_api.main import create_app
from domain.enums import HealthState, TradingMode, TradingStatus
from infrastructure.config import Settings


@pytest.fixture
def api_settings() -> Settings:
    """Base injoignable volontairement : port ferme sur l'hote local."""
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        service_name="test-api",
        database_url="postgresql+asyncpg://test:test@127.0.0.1:1/test",
        health_check_timeout_seconds=1.0,
    )


@pytest.fixture
async def client(api_settings: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app(api_settings)
    transport = ASGITransport(app=app)
    # Le lifespan initialise le moteur et le controle de securite.
    async with (
        AsyncClient(transport=transport, base_url="http://test") as http,
        app.router.lifespan_context(app),
    ):
        yield http


async def test_liveness_does_not_depend_on_the_database(client: AsyncClient) -> None:
    response = await client.get("/health/live")

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == HealthState.UP.value
    assert body["components"] == []


async def test_liveness_exposes_the_demo_lock(client: AsyncClient) -> None:
    body = (await client.get("/health/live")).json()

    assert body["demo_mode"] is True
    assert body["trading_mode"] == TradingMode.OBSERVE.value
    assert body["trading_status"] == TradingStatus.ENABLED.value


async def test_readiness_reports_503_when_database_is_unreachable(
    client: AsyncClient,
) -> None:
    response = await client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["state"] == HealthState.DOWN.value
    assert body["components"][0]["name"] == "postgresql"
    assert body["components"][0]["state"] == HealthState.DOWN.value


async def test_readiness_never_leaks_credentials(client: AsyncClient) -> None:
    """Le detail d'erreur ne doit pas contenir la DSN (mot de passe inclus)."""
    body = (await client.get("/health/ready")).text

    assert "test:test@" not in body
    assert "password" not in body.lower()


async def test_service_identity(client: AsyncClient) -> None:
    body = (await client.get("/")).json()

    assert body["service"] == "test-api"
    assert body["broker_environment"] == "DEMO"
    assert body["trading_status"] == TradingStatus.ENABLED.value


async def test_metrics_endpoint_exposes_prometheus_format(client: AsyncClient) -> None:
    await client.get("/health/live")

    response = await client.get("/metrics")

    assert response.status_code == 200
    assert "hermes_http_requests_total" in response.text
    assert "hermes_trading_enabled" in response.text


async def test_correlation_id_is_generated_and_returned(client: AsyncClient) -> None:
    response = await client.get("/health/live")

    assert response.headers[CORRELATION_HEADER]


async def test_correlation_id_from_caller_is_preserved(client: AsyncClient) -> None:
    response = await client.get("/health/live", headers={CORRELATION_HEADER: "corr-42"})

    assert response.headers[CORRELATION_HEADER] == "corr-42"
