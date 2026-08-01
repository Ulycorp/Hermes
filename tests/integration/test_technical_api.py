"""Service technical-engine via ASGI (PLAN section 32).

Le depot PostgreSQL est remplace par un depot en memoire alimente par le
MockMarketDataProvider : les tests verifient le contrat HTTP et le cablage
service -> moteur, pas la base (couverte par la CI migrations).
"""

from collections.abc import AsyncIterator
from datetime import datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from apps.technical_engine.main import create_app
from apps.technical_engine.routes import get_candle_repository
from domain.enums import STRUCTURAL_TIMEFRAMES
from domain.models import Pair
from engines.technical.versions import ENGINE_VERSION
from infrastructure.config import Settings
from infrastructure.market_data import (
    GENESIS,
    InMemoryCandleRepository,
    MockMarketDataProvider,
)

PAIR = Pair("EUR_USD")
DATA_END = GENESIS + timedelta(days=400)
# Suffixe Z : un `+00:00` en query string serait decode comme une espace.
AS_OF = DATA_END.isoformat().replace("+00:00", "Z")


@pytest.fixture
def api_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        database_url="postgresql+asyncpg://test:test@127.0.0.1:1/test",
    )


@pytest.fixture
async def repository() -> InMemoryCandleRepository:
    provider = MockMarketDataProvider(seed=11)
    repo = InMemoryCandleRepository()
    for timeframe in STRUCTURAL_TIMEFRAMES:
        window = timeframe.duration * 260
        candles = await provider.fetch_candles(
            PAIR, timeframe, start=DATA_END - window, end=DATA_END
        )
        await repo.insert_many(candles)
    return repo


@pytest.fixture
async def client(
    api_settings: Settings, repository: InMemoryCandleRepository
) -> AsyncIterator[AsyncClient]:
    app = create_app(api_settings)

    async def override() -> InMemoryCandleRepository:
        return repository

    app.dependency_overrides[get_candle_repository] = override
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as http,
        app.router.lifespan_context(app),
    ):
        yield http


async def test_service_identity_is_technical_engine(client: AsyncClient) -> None:
    body = (await client.get("/")).json()

    assert body["service"] == "technical-engine"
    assert body["demo_mode"] is True


async def test_single_timeframe_snapshot(client: AsyncClient) -> None:
    response = await client.get(f"/technical/EUR_USD/H1/snapshot?as_of={AS_OF}")

    assert response.status_code == 200
    body = response.json()
    assert body["pair"] == "EUR_USD"
    assert list(body["timeframes"].keys()) == ["H1"]
    view = body["timeframes"]["H1"]
    assert view["candle_count"] == 260
    assert view["dow"]["regime"] in {"BULLISH", "BEARISH", "RANGE", "TRANSITION", "UNKNOWN"}
    assert view["ema"]["ema200"] is not None
    assert view["warnings"] == []


async def test_multi_timeframe_snapshot_ordered_from_weekly(client: AsyncClient) -> None:
    response = await client.get(f"/technical/EUR_USD/multi-timeframe?as_of={AS_OF}")

    assert response.status_code == 200
    body = response.json()
    assert list(body["timeframes"].keys()) == ["W1", "D1", "H4", "H1"]
    assert body["engine_version"] == ENGINE_VERSION
    assert len(body["config_fingerprint"]) == 64


async def test_snapshot_is_deterministic_via_http(client: AsyncClient) -> None:
    first = await client.get(f"/technical/EUR_USD/multi-timeframe?as_of={AS_OF}")
    second = await client.get(f"/technical/EUR_USD/multi-timeframe?as_of={AS_OF}")

    assert first.content == second.content


async def test_as_of_limits_visible_history(client: AsyncClient) -> None:
    # A l'interieur de l'historique H1 charge (260 heures avant DATA_END).
    horizon = DATA_END - timedelta(hours=100)

    encoded = horizon.isoformat().replace("+00:00", "Z")
    response = await client.get(f"/technical/EUR_USD/H1/snapshot?as_of={encoded}")

    raw = response.json()["timeframes"]["H1"]["data_as_of"]
    data_as_of = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    assert data_as_of <= horizon


async def test_unknown_pair_is_404(client: AsyncClient) -> None:
    response = await client.get(f"/technical/AUD_CAD/H1/snapshot?as_of={AS_OF}")

    assert response.status_code == 404
    assert "NO_MARKET_DATA" in response.json()["detail"]


async def test_invalid_pair_is_422(client: AsyncClient) -> None:
    response = await client.get(f"/technical/EURUSD/H1/snapshot?as_of={AS_OF}")

    assert response.status_code == 422


async def test_invalid_timeframe_is_422(client: AsyncClient) -> None:
    response = await client.get(f"/technical/EUR_USD/H2/snapshot?as_of={AS_OF}")

    assert response.status_code == 422


async def test_naive_as_of_is_422(client: AsyncClient) -> None:
    naive = "2026-01-01T00:00:00"

    response = await client.get(f"/technical/EUR_USD/H1/snapshot?as_of={naive}")

    assert response.status_code == 422
    assert "timezone-aware" in response.json()["detail"]


async def test_count_below_minimum_is_422(client: AsyncClient) -> None:
    response = await client.get(f"/technical/EUR_USD/H1/snapshot?as_of={AS_OF}&count=10")

    assert response.status_code == 422


async def test_database_unavailable_is_503_without_dsn_leak(
    api_settings: Settings,
) -> None:
    """Sans override du depot, la base injoignable produit un 503 propre."""
    app = create_app(api_settings)
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as http,
        app.router.lifespan_context(app),
    ):
        response = await http.get(f"/technical/EUR_USD/H1/snapshot?as_of={AS_OF}")

    assert response.status_code == 503
    assert "DATABASE_UNAVAILABLE" in response.json()["detail"]
    assert "test:test@" not in response.text
