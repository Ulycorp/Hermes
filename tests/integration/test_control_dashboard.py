"""Cockpit de supervision (phase 14 — PLAN sections 116-119).

Contrainte de MASTER section 49 : « le dashboard n'est pas requis pour faire
fonctionner le moteur autonome ». La supervision **observe** ; ses six
actions passent par les memes controles que le reste du systeme et ne
court-circuitent rien.
"""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from apps.control_api import RELEASE_PHRASE, ControlContext, create_app
from domain.enums import RiskLockState, SetupState
from domain.models import Pair, Setup
from infrastructure.events import InMemoryEventRepository
from infrastructure.hermes import InMemoryDecisionRepository, InMemorySetupRepository
from infrastructure.post_trade import InMemoryPostTradeRepository
from tests.fixtures.execution import NOW, PAIR, VERSIONS, make_settings
from tests.fixtures.execution import Harness as ExecutionHarness


class RecordingAudit:
    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> None:
        self.entries.append(kwargs)


async def _always_decides(pair: Pair, *, trigger: str, now: datetime) -> bool:
    return True


class Cockpit:
    """Assemble le service de supervision sur des dependances en memoire."""

    def __init__(self, *, audit: RecordingAudit | None = None, trigger: Any = None) -> None:
        self.execution = ExecutionHarness()
        self.setups = InMemorySetupRepository()
        self.decisions = InMemoryDecisionRepository()
        self.events = InMemoryEventRepository()
        self.audit = audit
        self.context = ControlContext(
            risk=self.execution.risk,
            gateway=self.execution.gateway,
            decisions=self.decisions,
            setups=self.setups,
            events=self.events,
            post_trade=InMemoryPostTradeRepository(),
            audit_sink=audit,
            analysis_trigger=trigger,
        )
        self.app = create_app(make_settings(), context=self.context)


@pytest.fixture
async def cockpit() -> AsyncIterator[tuple[AsyncClient, Cockpit]]:
    built = Cockpit()
    transport = ASGITransport(app=built.app)
    async with AsyncClient(transport=transport, base_url="http://test") as http:
        yield (http, built)


READ_ENDPOINTS = [
    "/status",
    "/portfolio",
    "/positions",
    "/risk",
    "/setups",
    "/analyses",
    "/decisions",
    "/events",
    "/post-trade",
    "/lessons",
    "/system-health",
]


class TestReadEndpoints:
    """PLAN section 116 : onze endpoints, tous en lecture."""

    @pytest.mark.parametrize("path", READ_ENDPOINTS)
    async def test_every_documented_endpoint_answers(
        self, cockpit: tuple[AsyncClient, Cockpit], path: str
    ) -> None:
        client, _ = cockpit

        assert (await client.get(path)).status_code == 200

    async def test_status_exposes_the_lock_state(
        self, cockpit: tuple[AsyncClient, Cockpit]
    ) -> None:
        client, _ = cockpit

        body = (await client.get("/status")).json()

        assert body["lock_state"] == RiskLockState.ACTIVE.value
        assert body["paused"] is False

    async def test_risk_exposes_the_frozen_limits(
        self, cockpit: tuple[AsyncClient, Cockpit]
    ) -> None:
        """Les plafonds de sheet section 58 sont visibles, jamais modifiables."""
        client, _ = cockpit

        body = (await client.get("/risk")).json()

        assert body["limits"]["max_new_trades_per_day"] == 2
        assert body["limits"]["max_open_positions"] == 3
        assert body["limits"]["allowed_risk_levels"] == ["0.5", "0.75", "1.0"]

    async def test_reading_never_mutates_the_risk_state(
        self, cockpit: tuple[AsyncClient, Cockpit]
    ) -> None:
        client, built = cockpit
        before = (await built.execution.risk.current_state(now=NOW)).model_dump_json()

        for path in READ_ENDPOINTS:
            await client.get(path)

        after = (await built.execution.risk.current_state(now=NOW)).model_dump_json()
        assert after == before

    async def test_an_unknown_post_trade_report_is_404(
        self, cockpit: tuple[AsyncClient, Cockpit]
    ) -> None:
        client, _ = cockpit

        assert (await client.get("/post-trade/inconnue")).status_code == 404

    async def test_an_invalid_pair_is_422(self, cockpit: tuple[AsyncClient, Cockpit]) -> None:
        client, _ = cockpit

        assert (await client.get("/charts/PASUNEPAIRE")).status_code == 422

    async def test_without_a_context_everything_is_503(self) -> None:
        """Mieux vaut 503 que des donnees vides prises pour un systeme sain."""
        app = create_app(make_settings())
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/status")).status_code == 503

    async def test_the_chart_declares_when_no_engine_is_wired(
        self, cockpit: tuple[AsyncClient, Cockpit]
    ) -> None:
        """PLAN section 118 : les zones viennent du Zone Engine, pas du front."""
        client, _ = cockpit

        body = (await client.get("/charts/EUR_USD")).json()

        assert body["warning"] == "AUCUN_MOTEUR_DE_GRAPHIQUE_CONFIGURE"


class TestActions:
    """PLAN section 117 : six actions, toutes auditees."""

    async def test_pause_does_not_touch_the_risk_engine(
        self, cockpit: tuple[AsyncClient, Cockpit]
    ) -> None:
        """Une pause n'est pas un kill switch, et l'inverse non plus."""
        client, built = cockpit

        response = await client.post("/control/pause", json={"reason": "maintenance"})

        assert response.json()["accepted"] is True
        assert built.context.paused is True
        state = await built.execution.risk.current_state(now=NOW)
        assert state.lock_state is RiskLockState.ACTIVE
        assert state.kill_switch_engaged is False

    async def test_resume_clears_the_pause(self, cockpit: tuple[AsyncClient, Cockpit]) -> None:
        client, built = cockpit
        await client.post("/control/pause", json={"reason": "maintenance"})

        await client.post("/control/resume", json={"reason": "fin de maintenance"})

        assert built.context.paused is False

    async def test_the_kill_switch_goes_through_the_risk_engine(
        self, cockpit: tuple[AsyncClient, Cockpit]
    ) -> None:
        client, built = cockpit

        response = await client.post(
            "/control/kill-switch", json={"engage": True, "reason": "incident"}
        )

        assert response.json()["accepted"] is True
        state = await built.execution.risk.current_state(now=NOW)
        assert state.lock_state is RiskLockState.KILL_SWITCH

    async def test_releasing_requires_the_same_confirmation_as_the_risk_api(
        self, cockpit: tuple[AsyncClient, Cockpit]
    ) -> None:
        """RISK-021 : pas de chemin plus court par la supervision."""
        client, built = cockpit
        await client.post("/control/kill-switch", json={"engage": True, "reason": "incident"})

        refused = await client.post(
            "/control/kill-switch", json={"engage": False, "reason": "verifie"}
        )

        assert refused.json()["accepted"] is False
        assert "CONFIRMATION_REQUISE" in refused.json()["detail"]
        state = await built.execution.risk.current_state(now=NOW)
        assert state.lock_state is RiskLockState.KILL_SWITCH

        accepted = await client.post(
            "/control/kill-switch",
            json={
                "engage": False,
                "reason": "systeme verifie",
                "confirm_release": RELEASE_PHRASE,
            },
        )
        assert accepted.json()["accepted"] is True

    async def test_cancelling_a_setup_moves_its_state(
        self, cockpit: tuple[AsyncClient, Cockpit]
    ) -> None:
        client, built = cockpit
        setup = Setup(source="test", pair=PAIR, direction="LONG", strategy_versions=VERSIONS)
        await built.setups.save(setup)

        response = await client.post(
            f"/setups/{setup.id}/cancel", json={"reason": "these invalidee"}
        )

        assert response.json()["accepted"] is True
        stored = await built.setups.get(setup.id)
        assert stored is not None
        assert stored.state is SetupState.CANCELLED

    async def test_requesting_a_close_goes_through_risk_then_gateway(
        self, cockpit: tuple[AsyncClient, Cockpit]
    ) -> None:
        """Le dashboard n'a aucun acces broker (PLAN section 98)."""
        client, built = cockpit
        request = await built.execution.approved_request()
        result = await built.execution.gateway.execute(request, now=NOW)
        assert result.position_id is not None

        response = await client.post(
            f"/positions/{result.position_id}/request-close",
            json={"reason": "sortie manuelle"},
        )

        assert response.json()["accepted"] is True

    async def test_closing_an_unknown_position_is_refused_by_risk(
        self, cockpit: tuple[AsyncClient, Cockpit]
    ) -> None:
        client, _ = cockpit

        response = await client.post(f"/positions/{uuid4()}/request-close", json={"reason": "test"})

        assert response.json()["accepted"] is False
        assert "POSITION_NOT_FOUND" in response.json()["detail"]

    async def test_requesting_an_analysis_while_paused_is_refused(self) -> None:
        built = Cockpit(trigger=_always_decides)
        async with AsyncClient(
            transport=ASGITransport(app=built.app), base_url="http://test"
        ) as client:
            await client.post("/control/pause", json={"reason": "maintenance"})

            response = await client.post(
                "/control/request-analysis",
                json={"pair": "EUR_USD", "reason": "verification"},
            )

            assert response.json()["accepted"] is False
            assert response.json()["detail"] == "SYSTEME_EN_PAUSE"

    async def test_every_action_is_audited(self) -> None:
        """PLAN section 117 : « toutes les actions sont auditees »."""
        audit = RecordingAudit()
        built = Cockpit(audit=audit)
        async with AsyncClient(
            transport=ASGITransport(app=built.app), base_url="http://test"
        ) as client:
            await client.post("/control/pause", json={"reason": "maintenance", "actor": "yanis"})
            await client.post("/control/kill-switch", json={"engage": True, "reason": "incident"})

        assert len(audit.entries) == 2
        assert audit.entries[0]["action"] == "pause"
        assert audit.entries[0]["actor"] == "yanis"
        assert audit.entries[0]["reason"] == "maintenance"
        assert audit.entries[1]["action"] == "kill-switch"

    @pytest.mark.parametrize("payload", [{}, {"reason": "x"}])
    async def test_an_action_without_a_real_reason_is_rejected(
        self, cockpit: tuple[AsyncClient, Cockpit], payload: dict[str, Any]
    ) -> None:
        """Un audit sans motif est illisible six mois plus tard."""
        client, _ = cockpit

        assert (await client.post("/control/pause", json=payload)).status_code == 422


class TestNoOverride:
    """MASTER section 22 : « risk override : interdit »."""

    async def test_no_route_can_change_a_risk_limit(
        self, cockpit: tuple[AsyncClient, Cockpit]
    ) -> None:
        _, built = cockpit
        paths = [getattr(route, "path", "") for route in built.app.routes]

        assert not any("limit" in path for path in paths)
        assert not any("override" in path for path in paths)

    async def test_no_route_reaches_the_broker_directly(
        self, cockpit: tuple[AsyncClient, Cockpit]
    ) -> None:
        _, built = cockpit
        paths = [getattr(route, "path", "") for route in built.app.routes]

        assert not any("broker" in path for path in paths)
        assert not any("/orders" in path for path in paths)

    async def test_the_supervision_module_never_imports_a_broker_adapter(self) -> None:
        """Garde-fou structurel : le cockpit ne connait pas le broker."""
        import inspect

        from apps.control_api import context as module

        source = inspect.getsource(module)

        assert "BrokerAdapter" not in source
        assert "place_order" not in source
