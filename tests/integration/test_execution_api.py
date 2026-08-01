"""Service execution-gateway via ASGI (MASTER section 9).

Verifie le contrat HTTP et, surtout, que la surface exposee ne permet aucun
contournement du jeton d'approbation.
"""

from collections.abc import AsyncIterator
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from apps.execution_gateway.main import create_app
from apps.execution_gateway.routes import GatewayContext, get_context
from domain.models import CloseRequest, ModificationRequest, Price
from infrastructure.config import Settings
from tests.fixtures.execution import Harness, make_settings

D = Decimal


@pytest.fixture
def harness() -> Harness:
    return Harness()


@pytest.fixture
async def client(harness: Harness) -> AsyncIterator[AsyncClient]:
    app = create_app(harness.settings, broker=harness.broker)

    async def override() -> GatewayContext:
        return GatewayContext(
            gateway=harness.gateway,
            reconciliation=harness.reconciliation,
            repository=harness.repository,
        )

    app.dependency_overrides[get_context] = override
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as http,
        app.router.lifespan_context(app),
    ):
        yield http


async def test_service_identity(client: AsyncClient) -> None:
    body = (await client.get("/")).json()

    assert body["service"] == "execution-gateway"
    assert body["demo_mode"] is True


async def test_execute_returns_the_filled_order(client: AsyncClient, harness: Harness) -> None:
    request = await harness.approved_request()

    response = await client.post("/execution/execute", json=request.model_dump(mode="json"))

    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] is True
    assert body["outcome"] == "EXECUTED"
    assert body["reason"] == "ORDER_FILLED"
    assert body["order"]["status"] == "FILLED"


async def test_replay_over_http_is_a_duplicate(client: AsyncClient, harness: Harness) -> None:
    payload = (await harness.approved_request()).model_dump(mode="json")

    first = await client.post("/execution/execute", json=payload)
    second = await client.post("/execution/execute", json=payload)

    assert first.json()["outcome"] == "EXECUTED"
    assert second.json()["outcome"] == "DUPLICATE"
    assert len(harness.repository) == 1


async def test_refusal_is_a_result_not_an_http_error(client: AsyncClient, harness: Harness) -> None:
    """Un refus doit rester auditable : 200 avec motif et regle violee."""
    request = await harness.approved_request()
    forged = request.model_dump(mode="json")
    forged["approval"]["max_quantity"] = "999999999"

    response = await client.post("/execution/execute", json=forged)

    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] is False
    assert body["reason"] == "APPROVAL_SIGNATURE_INVALID"
    assert body["failed_rules"] == ["EXEC-001"]


async def test_execution_without_approval_field_is_rejected_by_schema(
    client: AsyncClient, harness: Harness
) -> None:
    """Le jeton n'est pas optionnel : le schema l'impose (EXEC-001)."""
    payload = (await harness.approved_request()).model_dump(mode="json")
    del payload["approval"]

    response = await client.post("/execution/execute", json=payload)

    assert response.status_code == 422


async def test_positions_endpoint_lists_open_positions(
    client: AsyncClient, harness: Harness
) -> None:
    await client.post(
        "/execution/execute",
        json=(await harness.approved_request()).model_dump(mode="json"),
    )

    response = await client.get("/execution/positions")

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["state"] == "OPEN"


async def test_modify_refuses_a_widened_stop(client: AsyncClient, harness: Harness) -> None:
    executed = await client.post(
        "/execution/execute",
        json=(await harness.approved_request()).model_dump(mode="json"),
    )
    position_id = executed.json()["position_id"]

    response = await client.post(
        "/execution/modify",
        json=ModificationRequest(position_id=position_id, new_stop=Price(D("1.0700"))).model_dump(
            mode="json"
        ),
    )

    body = response.json()
    assert body["accepted"] is False
    assert body["reason"] == "STOP_WIDENING_REFUSED"
    assert body["failed_rules"] == ["EXEC-014"]


async def test_close_then_close_again(client: AsyncClient, harness: Harness) -> None:
    executed = await client.post(
        "/execution/execute",
        json=(await harness.approved_request()).model_dump(mode="json"),
    )
    position_id = executed.json()["position_id"]
    payload = CloseRequest(position_id=position_id).model_dump(mode="json")

    first = await client.post("/execution/close", json=payload)
    second = await client.post("/execution/close", json=payload)

    assert first.json()["accepted"] is True
    assert second.json()["outcome"] == "DUPLICATE"


async def test_reconcile_reports_and_escalates(client: AsyncClient, harness: Harness) -> None:
    from domain.enums import Direction
    from domain.models import BrokerPosition
    from tests.fixtures.execution import NOW, PAIR

    harness.broker.inject_position(
        BrokerPosition(
            broker_position_id="pos-fantome",
            pair=PAIR,
            direction=Direction.LONG,
            quantity=D(1000),
            entry_price=Price(D("1.0800")),
            opened_at=NOW,
        )
    )

    response = await client.post("/execution/reconcile")

    assert response.status_code == 200
    body = response.json()
    assert body["kill_switch_engaged"] is True
    assert body["discrepancies"][0]["kind"] == "MISSING_LOCAL"


async def test_api_surface_has_no_bypass(client: AsyncClient) -> None:
    """Aucune route ne permet d'ecrire chez le broker sans jeton."""
    spec = (await client.get("/openapi.json")).json()
    execution_paths = sorted(p for p in spec["paths"] if p.startswith("/execution"))

    assert execution_paths == [
        "/execution/close",
        "/execution/execute",
        "/execution/modify",
        "/execution/positions",
        "/execution/reconcile",
    ]
    lowered = str(spec["paths"]).lower()
    assert "override" not in lowered
    assert "bypass" not in lowered


async def test_service_starts_and_warns_without_signing_key() -> None:
    """Sans cle, le service demarre mais refuse toute execution (EXEC-018)."""
    settings: Settings = make_settings(execution_signing_key=None)
    app = create_app(settings)
    transport = ASGITransport(app=app)

    async with (
        AsyncClient(transport=transport, base_url="http://test") as http,
        app.router.lifespan_context(app),
    ):
        response = await http.get("/health/live")

    assert response.status_code == 200


async def test_database_unavailable_is_503_without_dsn_leak() -> None:
    app = create_app(make_settings())
    transport = ASGITransport(app=app)

    async with (
        AsyncClient(transport=transport, base_url="http://test") as http,
        app.router.lifespan_context(app),
    ):
        response = await http.get("/execution/positions")

    assert response.status_code == 503
    assert "DATABASE_UNAVAILABLE" in response.json()["detail"]
    assert "test:test@" not in response.text
