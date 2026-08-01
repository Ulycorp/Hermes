"""Service zone-engine via ASGI (MASTER section 38 : exploitable par API)."""

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from apps.zone_engine.main import create_app
from apps.zone_engine.routes import get_candle_repository
from domain.enums import STRUCTURAL_TIMEFRAMES
from domain.models import Pair
from infrastructure.config import Settings
from infrastructure.market_data import (
    GENESIS,
    InMemoryCandleRepository,
    MockMarketDataProvider,
)

PAIR = Pair("EUR_USD")
DATA_END = GENESIS + timedelta(days=400)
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
        candles = await provider.fetch_candles(
            PAIR,
            timeframe,
            start=DATA_END - timeframe.duration * 260,
            end=DATA_END,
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


async def test_service_identity(client: AsyncClient) -> None:
    body = (await client.get("/")).json()

    assert body["service"] == "zone-engine"
    assert body["demo_mode"] is True


async def test_zone_map_is_multi_timeframe(client: AsyncClient) -> None:
    response = await client.get(f"/zones/EUR_USD?as_of={AS_OF}")

    assert response.status_code == 200
    body = response.json()
    assert body["pair"] == "EUR_USD"
    assert list(body["timeframes"].keys()) == ["W1", "D1", "H4", "H1"]
    assert body["engine_version"] == "1.0.0"
    assert len(body["config_fingerprint"]) == 64
    assert body["reference_price"] is not None


async def test_zone_map_is_deterministic_over_http(client: AsyncClient) -> None:
    first = await client.get(f"/zones/EUR_USD?as_of={AS_OF}")
    second = await client.get(f"/zones/EUR_USD?as_of={AS_OF}")

    assert first.content == second.content


async def test_single_timeframe_view(client: AsyncClient) -> None:
    response = await client.get(f"/zones/EUR_USD/H4?as_of={AS_OF}")

    assert response.status_code == 200
    body = response.json()
    assert body["timeframe"] == "H4"
    assert body["candle_count"] > 0
    for zone in body["zones"]:
        assert zone["timeframe"] == "H4"
        assert zone["status"] in {"CANDIDATE", "ACTIVE", "BROKEN", "FLIPPED", "EXPIRED"}


async def test_zones_carry_their_audit_subscores(client: AsyncClient) -> None:
    body = (await client.get(f"/zones/EUR_USD/H4?as_of={AS_OF}")).json()

    assert body["zones"], "aucune zone produite sur le jeu de demonstration"
    score = body["zones"][0]["score"]
    for component in (
        "timeframe_weight",
        "touch_count",
        "reaction_amplitude",
        "recency",
        "confluence",
        "role_flip",
    ):
        assert component in score


async def test_obstacles_endpoint(client: AsyncClient) -> None:
    zone_map = (await client.get(f"/zones/EUR_USD?as_of={AS_OF}")).json()
    reference = zone_map["reference_price"]
    entry = float(reference)

    response = await client.post(
        "/zones/EUR_USD/obstacles",
        json={
            "direction": "LONG",
            "entry": str(entry),
            "target": str(entry * 1.02),
            "stop": str(entry * 0.99),
            "as_of": AS_OF,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["direction"] == "LONG"
    assert body["original_rr"] is not None
    assert isinstance(body["obstacles"], list)
    # Aucune decision metier ne sort de cet endpoint.
    assert "decision" not in body


async def test_obstacles_rejects_incoherent_scenario(client: AsyncClient) -> None:
    response = await client.post(
        "/zones/EUR_USD/obstacles",
        json={"direction": "LONG", "entry": "1.1000", "target": "1.0900", "as_of": AS_OF},
    )

    assert response.status_code == 422
    assert "incoherent" in response.json()["detail"]


async def test_incoherent_scenario_is_rejected_even_without_database(
    api_settings: Settings,
) -> None:
    """L'entree malformee produit la meme erreur, base disponible ou non."""
    app = create_app(api_settings)
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as http,
        app.router.lifespan_context(app),
    ):
        response = await http.post(
            "/zones/EUR_USD/obstacles",
            json={"direction": "SHORT", "entry": "1.0900", "target": "1.1000"},
        )

    assert response.status_code == 422
    assert "incoherent" in response.json()["detail"]


async def test_unknown_pair_is_404(client: AsyncClient) -> None:
    response = await client.get(f"/zones/AUD_CAD?as_of={AS_OF}")

    assert response.status_code == 404
    assert "NO_MARKET_DATA" in response.json()["detail"]


async def test_invalid_pair_is_422(client: AsyncClient) -> None:
    response = await client.get(f"/zones/EURUSD?as_of={AS_OF}")

    assert response.status_code == 422


async def test_naive_as_of_is_422(client: AsyncClient) -> None:
    response = await client.get("/zones/EUR_USD?as_of=2026-01-01T00:00:00")

    assert response.status_code == 422
    assert "timezone-aware" in response.json()["detail"]


async def test_database_unavailable_is_503_without_dsn_leak(
    api_settings: Settings,
) -> None:
    app = create_app(api_settings)
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as http,
        app.router.lifespan_context(app),
    ):
        response = await http.get(f"/zones/EUR_USD?as_of={AS_OF}")

    assert response.status_code == 503
    assert "DATABASE_UNAVAILABLE" in response.json()["detail"]
    assert "test:test@" not in response.text
