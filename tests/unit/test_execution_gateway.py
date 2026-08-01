"""Execution Gateway (MASTER section 9, PLAN sections 62-65).

Le critere de sortie de la phase (MASTER section 40) est verifie ici :
« trade demo de bout en bout **uniquement apres validation Risk Engine** ».
"""

import re
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from domain.enums import (
    Direction,
    ExecutionOutcome,
    OrderSide,
    OrderStatus,
    PositionState,
    RiskLockState,
)
from domain.models import CloseRequest, ModificationRequest, Price
from gateways.execution import CODE_TO_RULE, client_order_id_for
from gateways.execution.rules import RULES
from infrastructure.broker import MockBrokerConfig
from tests.fixtures.execution import (
    ENTRY,
    NOW,
    OTHER_KEY,
    PAIR,
    STOP,
    Harness,
    make_approval,
    make_request,
    make_settings,
)

D = Decimal


class TestEndToEnd:
    """MASTER section 40 : le chemin complet, valide par le Risk Engine."""

    async def test_approved_proposal_reaches_the_broker(self) -> None:
        harness = Harness()
        request = await harness.approved_request()

        result = await harness.gateway.execute(request, now=NOW)

        assert result.accepted is True
        assert result.outcome is ExecutionOutcome.EXECUTED
        assert result.reason == "ORDER_FILLED"
        assert result.order is not None
        assert result.order.status is OrderStatus.FILLED
        assert result.position_id is not None

    async def test_fill_creates_a_local_position_and_reserves_risk(self) -> None:
        harness = Harness()
        request = await harness.approved_request()

        result = await harness.gateway.execute(request, now=NOW)

        positions = await harness.repository.list_open_positions()
        assert len(positions) == 1
        assert positions[0].state is PositionState.OPEN
        assert positions[0].id == result.position_id

        state = await harness.risk.current_state(now=NOW)
        assert state.new_trades_today == 1
        assert state.open_positions == 1
        assert state.daily_risk_reserved.amount == D(1000)

    async def test_target_hit_closes_and_locks_the_day(self) -> None:
        harness = Harness()
        await harness.gateway.execute(await harness.approved_request(), now=NOW)

        closed = harness.broker.advance_price(PAIR, D("1.0920"))
        await harness.gateway.record_broker_closure(
            closed[0].broker_position_id, closed[0].realized_pnl, now=NOW
        )

        state = await harness.risk.current_state(now=NOW)
        assert state.closed_wins_today == 1
        assert state.lock_state is RiskLockState.LOCKED_WIN
        assert state.open_positions == 0

    async def test_broker_closure_is_idempotent(self) -> None:
        harness = Harness()
        await harness.gateway.execute(await harness.approved_request(), now=NOW)
        closed = harness.broker.advance_price(PAIR, D("1.0920"))

        first = await harness.gateway.record_broker_closure(
            closed[0].broker_position_id, closed[0].realized_pnl, now=NOW
        )
        second = await harness.gateway.record_broker_closure(
            closed[0].broker_position_id, closed[0].realized_pnl, now=NOW
        )

        assert first is not None
        assert second is None
        state = await harness.risk.current_state(now=NOW)
        assert state.closed_wins_today == 1


class TestApprovalIsMandatory:
    """MASTER section 9 : sans jeton valide, rien ne passe."""

    async def test_forged_token_is_refused(self) -> None:
        harness = Harness()
        request = make_request(make_approval(secret=OTHER_KEY))

        result = await harness.gateway.execute(request, now=NOW)

        assert result.accepted is False
        assert result.reason == "APPROVAL_SIGNATURE_INVALID"
        assert result.failed_rules == ["EXEC-001"]
        assert len(harness.repository) == 0

    async def test_tampered_quantity_is_refused(self) -> None:
        """Augmenter la taille apres approbation invalide la signature."""
        harness = Harness()
        approval = make_approval(max_quantity=D(100000))
        forged = approval.model_copy(update={"max_quantity": D(1000000)})

        result = await harness.gateway.execute(make_request(forged, quantity=D(1000000)), now=NOW)

        assert result.reason == "APPROVAL_SIGNATURE_INVALID"

    async def test_expired_token_is_refused(self) -> None:
        harness = Harness()
        request = make_request(make_approval(ttl_seconds=300))

        result = await harness.gateway.execute(request, now=NOW + timedelta(seconds=301))

        assert result.reason == "APPROVAL_EXPIRED"
        assert result.failed_rules == ["EXEC-003"]

    async def test_quantity_above_approved_is_refused(self) -> None:
        harness = Harness()
        approval = make_approval(max_quantity=D(100000))

        result = await harness.gateway.execute(make_request(approval, quantity=D(100001)), now=NOW)

        assert result.reason == "QUANTITY_ABOVE_APPROVED"
        assert result.failed_rules == ["EXEC-005"]

    async def test_entry_outside_the_band_is_refused(self) -> None:
        harness = Harness()
        approval = make_approval(entry_tolerance=D("0.0005"))

        result = await harness.gateway.execute(
            make_request(approval, requested_price=Price(D("1.0900"))), now=NOW
        )

        assert result.reason == "ENTRY_OUT_OF_BOUNDS"
        assert result.failed_rules == ["EXEC-006"]

    async def test_no_signing_key_blocks_everything(self) -> None:
        """EXEC-018 : sans cle, aucune execution possible."""
        harness = Harness(settings=make_settings(execution_signing_key=None), signing_key=None)

        result = await harness.gateway.execute(make_request(make_approval()), now=NOW)

        assert result.reason == "SIGNING_KEY_MISSING"
        assert result.failed_rules == ["EXEC-018"]


class TestIdempotence:
    """PLAN section 64 : un rejeu ne cree jamais un second ordre."""

    async def test_replay_returns_the_same_order(self) -> None:
        harness = Harness()
        request = await harness.approved_request()

        first = await harness.gateway.execute(request, now=NOW)
        second = await harness.gateway.execute(request, now=NOW)

        assert first.outcome is ExecutionOutcome.EXECUTED
        assert second.outcome is ExecutionOutcome.DUPLICATE
        assert second.order is not None
        assert first.order is not None
        assert second.order.id == first.order.id
        assert len(harness.repository) == 1

    async def test_approval_finances_a_single_order(self) -> None:
        """MASTER section 9 : usage unique du jeton (EXEC-004)."""
        harness = Harness()
        request = await harness.approved_request()
        await harness.gateway.execute(request, now=NOW)

        # Nouvelle requete, meme jeton.
        reused = request.model_copy(update={"execution_request_id": uuid4()})
        result = await harness.gateway.execute(reused, now=NOW)

        assert result.reason == "APPROVAL_ALREADY_USED"
        assert result.failed_rules == ["EXEC-004"]
        assert len(harness.repository) == 1

    async def test_client_order_id_is_deterministic(self) -> None:
        harness = Harness()
        request = await harness.approved_request()

        result = await harness.gateway.execute(request, now=NOW)

        assert result.order is not None
        assert result.order.client_order_id == client_order_id_for(request.execution_request_id)


class TestBrokerFailures:
    async def test_explicit_rejection_is_recorded(self) -> None:
        harness = Harness()
        harness.broker.reject_next_orders("MARKET_CLOSED")
        request = await harness.approved_request()

        result = await harness.gateway.execute(request, now=NOW)

        assert result.outcome is ExecutionOutcome.REJECTED
        assert result.reason == "BROKER_REJECTED"
        assert result.order is not None
        assert result.order.status is OrderStatus.REJECTED
        assert result.order.reject_reason == "MARKET_CLOSED"

    async def test_disconnect_never_replays_and_flags_reconciliation(self) -> None:
        """EXEC-012 : issue inconnue -> jamais de retry aveugle."""
        harness = Harness()
        request = await harness.approved_request()
        harness.broker.disconnect()

        result = await harness.gateway.execute(request, now=NOW)

        assert result.outcome is ExecutionOutcome.FAILED
        assert result.reason == "BROKER_UNAVAILABLE"
        assert result.order is not None
        assert result.order.status is OrderStatus.UNKNOWN
        assert result.order.needs_reconciliation is True

        pending = await harness.repository.list_orders_needing_reconciliation()
        assert len(pending) == 1

    async def test_replaying_after_disconnect_does_not_create_a_second_order(self) -> None:
        harness = Harness()
        request = await harness.approved_request()
        harness.broker.disconnect()
        await harness.gateway.execute(request, now=NOW)

        harness.broker.reconnect()
        replay = await harness.gateway.execute(request, now=NOW)

        assert replay.outcome is ExecutionOutcome.DUPLICATE
        assert len(harness.repository) == 1


class TestOperatingModes:
    @pytest.mark.parametrize("mode", ["OBSERVE", "SHADOW"])
    async def test_non_executing_modes_refuse_writes(self, mode: str) -> None:
        """EXEC-010 : OBSERVE et SHADOW n'emettent aucun ordre."""
        harness = Harness(settings=make_settings(trading_mode=mode))

        result = await harness.gateway.execute(make_request(make_approval()), now=NOW)

        assert result.reason == "WRITES_NOT_ALLOWED"
        assert result.failed_rules == ["EXEC-010"]

    async def test_manual_approval_mode_requires_a_human(self) -> None:
        """EXEC-011 : en DEMO_MANUAL_APPROVAL, un humain confirme."""
        harness = Harness(settings=make_settings(trading_mode="DEMO_MANUAL_APPROVAL"))
        request = await harness.approved_request()

        refused = await harness.gateway.execute(request, now=NOW)
        confirmed = await harness.gateway.execute(
            request.model_copy(update={"human_approved": True}), now=NOW
        )

        assert refused.reason == "HUMAN_APPROVAL_REQUIRED"
        assert confirmed.accepted is True


class TestSlippageBreach:
    async def test_fill_outside_the_band_engages_the_kill_switch(self) -> None:
        """EXEC-017 / MASTER section 24 : slippage extreme."""
        harness = Harness(broker_config=MockBrokerConfig(slippage=D("0.0050")))
        request = await harness.approved_request()

        result = await harness.gateway.execute(request, now=NOW)

        assert result.accepted is True  # l'ordre est bien passe
        assert result.order is not None
        assert result.order.slippage_breach is True
        state = await harness.risk.current_state(now=NOW)
        assert state.lock_state is RiskLockState.KILL_SWITCH

    async def test_normal_slippage_does_not_breach(self) -> None:
        harness = Harness(broker_config=MockBrokerConfig(slippage=D("0.0001")))
        request = await harness.approved_request()

        result = await harness.gateway.execute(request, now=NOW)

        assert result.order is not None
        assert result.order.slippage_breach is False
        assert result.order.slippage == D("0.0001")
        state = await harness.risk.current_state(now=NOW)
        assert state.lock_state is not RiskLockState.KILL_SWITCH


class TestModification:
    async def _open(self, harness: Harness):  # type: ignore[no-untyped-def]
        result = await harness.gateway.execute(await harness.approved_request(), now=NOW)
        assert result.position_id is not None
        return result.position_id

    async def test_tightening_the_stop_is_allowed(self) -> None:
        harness = Harness()
        position_id = await self._open(harness)

        result = await harness.gateway.modify(
            ModificationRequest(position_id=position_id, new_stop=Price(D("1.0800"))),
            now=NOW,
        )

        assert result.accepted is True
        position = await harness.repository.get_position(position_id)
        assert position is not None
        assert position.stop == Price(D("1.0800"))

    async def test_widening_the_stop_is_refused(self) -> None:
        """EXEC-014 / RISK-014 : interdiction absolue."""
        harness = Harness()
        position_id = await self._open(harness)

        result = await harness.gateway.modify(
            ModificationRequest(position_id=position_id, new_stop=Price(D("1.0700"))),
            now=NOW,
        )

        assert result.accepted is False
        assert result.reason == "STOP_WIDENING_REFUSED"
        assert result.failed_rules == ["EXEC-014"]
        position = await harness.repository.get_position(position_id)
        assert position is not None
        assert position.stop == STOP

    async def test_target_can_be_moved(self) -> None:
        harness = Harness()
        position_id = await self._open(harness)

        result = await harness.gateway.modify(
            ModificationRequest(position_id=position_id, new_target=Price(D("1.0950"))),
            now=NOW,
        )

        assert result.accepted is True

    async def test_modification_requires_an_existing_position(self) -> None:
        harness = Harness()

        result = await harness.gateway.modify(
            ModificationRequest(position_id=uuid4(), new_stop=Price(D("1.0800"))),
            now=NOW,
        )

        assert result.reason == "POSITION_NOT_FOUND"

    def test_no_quantity_field_exists(self) -> None:
        """EXEC-015 : le pyramiding est structurellement impossible."""
        assert "quantity" not in ModificationRequest.model_fields


class TestClose:
    async def test_close_records_the_pnl_and_frees_the_slot(self) -> None:
        harness = Harness()
        result = await harness.gateway.execute(await harness.approved_request(), now=NOW)
        assert result.position_id is not None
        harness.broker.set_price(PAIR, D("1.0850"))

        closed = await harness.gateway.close(CloseRequest(position_id=result.position_id), now=NOW)

        assert closed.accepted is True
        state = await harness.risk.current_state(now=NOW)
        assert state.open_positions == 0
        assert state.closed_wins_today == 1

    async def test_second_close_is_a_duplicate(self) -> None:
        """EXEC-016 : aucune double cloture, aucun double comptage."""
        harness = Harness()
        result = await harness.gateway.execute(await harness.approved_request(), now=NOW)
        assert result.position_id is not None
        # Prix favorable : la premiere cloture doit compter comme un gain,
        # sinon le double comptage passerait inapercu.
        harness.broker.set_price(PAIR, D("1.0850"))
        request = CloseRequest(position_id=result.position_id)
        await harness.gateway.close(request, now=NOW)

        again = await harness.gateway.close(request, now=NOW)

        assert again.outcome is ExecutionOutcome.DUPLICATE
        assert again.reason == "POSITION_ALREADY_CLOSED"
        state = await harness.risk.current_state(now=NOW)
        assert state.closed_wins_today == 1


class TestAudit:
    MATRIX = (
        Path(__file__).resolve().parents[2] / "docs" / "architecture" / "business-rules-matrix.md"
    )

    def test_every_rejection_code_maps_to_a_rule(self) -> None:
        for code, rule_id in CODE_TO_RULE.items():
            assert rule_id in RULES, f"code {code} vise une regle inconnue {rule_id}"

    def test_registry_and_matrix_document_stay_synchronised(self) -> None:
        """Un ID de refus doit rester auditable dans la matrice (phase 0, etape 0.2)."""
        content = self.MATRIX.read_text(encoding="utf-8")
        documented = set(re.findall(r"EXEC-\d{3}", content))

        assert documented == set(RULES)

    def test_rule_ids_are_stable_and_well_formed(self) -> None:
        for rule_id, entry in RULES.items():
            assert rule_id == entry.rule_id
            assert rule_id.startswith("EXEC-")
            assert entry.statement
            assert entry.source

    async def test_order_records_the_full_binding(self) -> None:
        harness = Harness()
        request = await harness.approved_request()

        result = await harness.gateway.execute(request, now=NOW)

        assert result.order is not None
        order = result.order
        assert order.execution_request_id == request.execution_request_id
        assert order.approval_id == request.approval.approval_id
        assert order.decision_id == request.decision_id
        assert order.direction is Direction.LONG
        assert order.side is OrderSide.BUY
        assert order.filled_price is not None
        assert order.submitted_at is not None
        assert order.filled_at is not None
        assert order.requested_price == ENTRY
