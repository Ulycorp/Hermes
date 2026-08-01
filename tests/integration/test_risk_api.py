"""Service risk-engine via ASGI (PLAN section 58).

Critere de sortie de la phase (MASTER section 39) : **aucune violation
possible via l'API publique**. Les tests verifient donc aussi la surface :
exactement six endpoints, aucun override, aucune mutation de compteurs.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from apps.risk_engine.main import create_app
from apps.risk_engine.routes import get_risk_service
from domain.models import Money
from engines.risk import RiskEngineConfig
from infrastructure.config import Settings
from infrastructure.risk import (
    InMemoryRiskEvaluationRepository,
    InMemoryRiskStateRepository,
    RiskService,
)
from tests.fixtures.session_context import ConformingSessionSource

D = Decimal

PROPOSAL = {
    "pair": "EUR_USD",
    "direction": "LONG",
    "entry": "1.0820",
    "stop": "1.0770",
    "target": "1.0920",
    "quality_score": 95,
    "strategy_versions": {"fundamental": "1.0.0", "technical": "1.0.0", "risk": "1.0.0"},
}
INSTRUMENT = {
    "pair": "EUR_USD",
    "pip_size": "0.0001",
    "quote_to_account_rate": "1",
    "account_currency": "EUR",
}


@pytest.fixture
def api_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        environment="test",
        database_url="postgresql+asyncpg://test:test@127.0.0.1:1/test",
    )


#: Instant d'evaluation de tous les appels d'API : lundi 3 aout 2026, 11h00
#: heure de Paris. Phase `LONDON_PRIME`, fenetre EUR/USD ouverte.
#:
#: Le point est important : depuis l'enrichissement day trading, le Risk
#: Engine recalcule lui-meme la phase et la fenetre a l'instant de
#: l'evaluation. `POST /risk/evaluate` n'accepte deliberement **aucun**
#: horodatage — laisser l'appelant choisir son instant reviendrait a le
#: laisser choisir sa fenetre. Le controle du temps appartient donc au test,
#: et se fait ici, a la construction du service.
EVALUATED_AT = datetime(2026, 8, 3, 9, 0, tzinfo=UTC)


class FixedInstantRiskService(RiskService):
    """Service dont l'evaluation est ancree a un instant connu.

    Sans cela, la suite dependrait de l'heure a laquelle elle tourne : verte
    a 11h00, rouge a 06h00 parce que la fenetre EUR/USD n'est pas ouverte.
    """

    async def evaluate(  # type: ignore[override]
        self, proposal, *, portfolio=None, instrument=None, analysis=None, now=None
    ):
        return await super().evaluate(
            proposal,
            portfolio=portfolio,
            instrument=instrument,
            analysis=analysis,
            now=now or EVALUATED_AT,
        )


@pytest.fixture
async def client(api_settings: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app(api_settings)
    service = FixedInstantRiskService(
        InMemoryRiskStateRepository(),
        InMemoryRiskEvaluationRepository(),
        config=RiskEngineConfig(),
        reference_equity=Money.of(D(100000), "EUR"),
        session_source=ConformingSessionSource(),
    )

    async def override():  # type: ignore[no-untyped-def]
        yield service

    app.dependency_overrides[get_risk_service] = override
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as http,
        app.router.lifespan_context(app),
    ):
        yield http


async def test_service_identity(client: AsyncClient) -> None:
    body = (await client.get("/")).json()

    assert body["service"] == "risk-engine"
    assert body["demo_mode"] is True


async def test_evaluate_approves_and_returns_the_sheet_51_shape(client: AsyncClient) -> None:
    response = await client.post(
        "/risk/evaluate", json={"proposal": PROPOSAL, "instrument": INSTRUMENT}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["approved"] is True
    assert D(body["risk_pct"]) == D("1.0")
    assert D(body["risk_amount"]["amount"]) == D(1000)
    assert body["position_size"] is not None
    assert D(body["daily_risk_after_trade_pct"]) == D("1.0")
    assert body["open_positions_after_trade"] == 1
    assert body["reason"] == "APPROVED_WITHIN_LIMITS"


async def test_evaluate_rejection_is_explicit_and_audited(client: AsyncClient) -> None:
    bad = {**PROPOSAL, "target": "1.0880"}  # R/R 1.2

    response = await client.post("/risk/evaluate", json={"proposal": bad, "instrument": INSTRUMENT})

    body = response.json()
    assert response.status_code == 200
    assert body["approved"] is False
    assert body["reason"] == "RR_BELOW_MINIMUM"
    assert "RISK-010" in body["failed_rules"]
    assert D(body["computed_rr"]) == D("1.2")


async def test_proposal_with_a_size_field_is_rejected_by_schema(client: AsyncClient) -> None:
    """sheet §50 : Hermes ne transmet pas de taille — le schema l'interdit."""
    smuggled = {**PROPOSAL, "position_size": 500000}

    response = await client.post(
        "/risk/evaluate", json={"proposal": smuggled, "instrument": INSTRUMENT}
    )

    assert response.status_code == 422


async def test_size_endpoint_computes_from_the_stop(client: AsyncClient) -> None:
    response = await client.post(
        "/risk/size",
        json={"risk_pct": "0.75", "entry": "1.0820", "stop": "1.0770", "instrument": INSTRUMENT},
    )

    assert response.status_code == 200
    body = response.json()
    assert D(body["risk_amount"]["amount"]) == D(750)
    assert D(body["units"]) > 0


async def test_size_rejects_intermediate_levels(client: AsyncClient) -> None:
    response = await client.post(
        "/risk/size",
        json={"risk_pct": "0.6", "entry": "1.0820", "stop": "1.0770", "instrument": INSTRUMENT},
    )

    assert response.status_code == 422
    assert "RISK-003" in response.json()["detail"]


async def test_state_budget_and_slots(client: AsyncClient) -> None:
    state = (await client.get("/risk/state")).json()
    budget = (await client.get("/risk/budget")).json()
    slots = (await client.get("/risk/slots")).json()

    assert state["lock_state"] == "ACTIVE"
    assert D(budget["daily_risk_limit"]) == D(2000)
    assert D(budget["remaining_pct"]) == D(2)
    assert slots["slots_by_day"] == 2
    assert slots["slots_by_portfolio"] == 3
    assert slots["available_new_trades"] == 2


async def test_kill_switch_engage_then_everything_is_rejected(client: AsyncClient) -> None:
    engaged = await client.post(
        "/risk/kill-switch", json={"engage": True, "reason": "test incident"}
    )
    assert engaged.status_code == 200
    assert engaged.json()["lock_state"] == "KILL_SWITCH"

    evaluation = await client.post(
        "/risk/evaluate", json={"proposal": PROPOSAL, "instrument": INSTRUMENT}
    )
    assert evaluation.json()["reason"] == "KILL_SWITCH_ENGAGED"

    slots = (await client.get("/risk/slots")).json()
    assert slots["available_new_trades"] == 0


async def test_kill_switch_release_requires_confirmation(client: AsyncClient) -> None:
    await client.post("/risk/kill-switch", json={"engage": True, "reason": "test incident"})

    refused = await client.post(
        "/risk/kill-switch", json={"engage": False, "reason": "oubli de confirmation"}
    )
    assert refused.status_code == 422

    released = await client.post(
        "/risk/kill-switch",
        json={
            "engage": False,
            "reason": "systeme valide",
            "confirm_release": "RELEASE_KILL_SWITCH",
        },
    )
    assert released.status_code == 200
    assert released.json()["lock_state"] == "ACTIVE"


async def test_api_surface_is_exactly_the_six_documented_endpoints(
    client: AsyncClient,
) -> None:
    """PLAN §58 + RISK-023 : pas d'override, pas de mutation de compteurs."""
    spec = (await client.get("/openapi.json")).json()
    risk_paths = sorted(path for path in spec["paths"] if path.startswith("/risk"))

    assert risk_paths == [
        "/risk/budget",
        "/risk/evaluate",
        "/risk/kill-switch",
        "/risk/size",
        "/risk/slots",
        "/risk/state",
    ]
    assert "override" not in str(spec["paths"]).lower()


async def test_database_unavailable_is_503_without_dsn_leak(
    api_settings: Settings,
) -> None:
    app = create_app(api_settings)
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as http,
        app.router.lifespan_context(app),
    ):
        response = await http.get("/risk/state")

    assert response.status_code == 503
    assert "DATABASE_UNAVAILABLE" in response.json()["detail"]
    assert "test:test@" not in response.text
