"""Execution Gateway (MASTER section 9, PLAN sections 62-64).

Couche obligatoire entre Hermes et le broker. Ordre des controles :

     1. cle de signature presente                 -> SIGNING_KEY_MISSING
     2. broker en environnement DEMO              -> BROKER_ENVIRONMENT_REFUSED
     3. mode operationnel autorisant l'ecriture   -> WRITES_NOT_ALLOWED
     4. confirmation humaine si DEMO_MANUAL       -> HUMAN_APPROVAL_REQUIRED
     5. rejeu deja traite                         -> DUPLICATE (meme resultat)
     6. jeton : signature, expiration, liaison    -> APPROVAL_*
     7. reservation atomique des cles d'unicite   -> APPROVAL_ALREADY_USED...
     8. appel broker
     9. suites : fill, refus, ou issue inconnue

Le pas 7 precede l'appel broker : « persister avant d'agir » (MASTER §7)
s'applique aussi ici. Si le processus meurt entre 7 et 9, l'ordre reste
visible en base et la reconciliation le retrouve — rien n'est perdu, rien
n'est rejoue a l'aveugle.
"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import SecretStr

from domain.clock import utc_now
from domain.enums import (
    BrokerEnvironment,
    Direction,
    ExecutionOutcome,
    OrderStatus,
    PositionState,
    TradingMode,
)
from domain.models import (
    BrokerOrder,
    BrokerOrderRequest,
    CloseRequest,
    ExecutionRequest,
    ExecutionResult,
    ModificationRequest,
    Money,
    Order,
    Position,
)
from domain.services.approval import ApprovalError, verify_approval
from engines.risk import stop_modification_allowed
from gateways.execution.versions import GATEWAY_VERSION
from infrastructure.broker import (
    BrokerAdapter,
    BrokerUnavailable,
    DuplicateClientOrderId,
    OrderRejected,
    UnknownPosition,
)
from infrastructure.config import Settings, evaluate_trading_safety
from infrastructure.execution.repository import (
    ApprovalAlreadyUsed,
    DuplicateClientOrder,
    DuplicateExecutionRequest,
    ExecutionRepository,
)
from infrastructure.logging import get_logger
from infrastructure.risk import RiskService

_logger = get_logger("execution-gateway")

#: code de refus -> regle metier violee (registre EXEC-xxx).
CODE_TO_RULE: dict[str, str] = {
    "SIGNING_KEY_MISSING": "EXEC-018",
    "BROKER_ENVIRONMENT_REFUSED": "EXEC-019",
    "WRITES_NOT_ALLOWED": "EXEC-010",
    "HUMAN_APPROVAL_REQUIRED": "EXEC-011",
    "APPROVAL_SIGNATURE_INVALID": "EXEC-001",
    "APPROVAL_EXPIRED": "EXEC-003",
    "APPROVAL_MISMATCH": "EXEC-002",
    "QUANTITY_ABOVE_APPROVED": "EXEC-005",
    "ENTRY_OUT_OF_BOUNDS": "EXEC-006",
    "APPROVAL_ALREADY_USED": "EXEC-004",
    "CLIENT_ORDER_ID_REUSED": "EXEC-008",
    "BROKER_REJECTED": "EXEC-009",
    "BROKER_UNAVAILABLE": "EXEC-012",
    "STOP_WIDENING_REFUSED": "EXEC-014",
    "POSITION_NOT_FOUND": "EXEC-016",
    "POSITION_ALREADY_CLOSED": "EXEC-016",
}


def client_order_id_for(execution_request_id: UUID) -> str:
    """Identifiant client deterministe : un rejeu produit le meme.

    Le broker peut ainsi refuser lui-meme le doublon (PLAN section 64).
    """
    return f"hx-{execution_request_id.hex}"


class ExecutionGateway:
    """Unique composant autorise a ecrire chez le broker (MASTER section 22)."""

    def __init__(
        self,
        repository: ExecutionRepository,
        broker: BrokerAdapter,
        risk: RiskService,
        *,
        settings: Settings,
    ) -> None:
        self._repository = repository
        #: Lecture seule, pour les composants qui doivent consulter une
        #: position avant de demander une action (pipeline, PLAN §97-98).
        self.repository = repository
        self._broker = broker
        self._risk = risk
        self._settings = settings

    # -- Execution -------------------------------------------------------

    async def execute(
        self, request: ExecutionRequest, *, now: datetime | None = None
    ) -> ExecutionResult:
        """Traite une requete d'execution de bout en bout."""
        at = now or utc_now()

        gate = self._check_gates(request)
        if gate is not None:
            return self._refuse(request, gate)

        existing = await self._repository.find_order_by_request(request.execution_request_id)
        if existing is not None:
            _logger.info(
                "requete d'execution rejouee",
                execution_request_id=str(request.execution_request_id),
                client_order_id=existing.client_order_id,
                status=existing.status.value,
            )
            return await self._duplicate(request, existing)

        try:
            verify_approval(request, secret=self._signing_key(), now=at)
        except ApprovalError as exc:
            _logger.warning(
                "jeton d'approbation refuse",
                code=exc.code,
                detail=exc.detail,
                decision_id=str(request.decision_id),
            )
            return self._refuse(request, exc.code)

        order = Order(
            source="execution-gateway",
            correlation_id=request.correlation_id,
            execution_request_id=request.execution_request_id,
            client_order_id=client_order_id_for(request.execution_request_id),
            approval_id=request.approval.approval_id,
            decision_id=request.decision_id,
            pair=request.pair,
            direction=request.approval.direction,
            side=request.side,
            order_type=request.order_type,
            quantity=request.quantity,
            requested_price=request.requested_price,
            stop=request.stop,
            target=request.target,
            status=OrderStatus.PENDING,
        )

        try:
            await self._repository.insert_order(order)
        except DuplicateExecutionRequest:
            replayed = await self._repository.find_order_by_request(request.execution_request_id)
            return await self._duplicate(request, replayed)
        except ApprovalAlreadyUsed:
            return self._refuse(request, "APPROVAL_ALREADY_USED")
        except DuplicateClientOrder:
            return self._refuse(request, "CLIENT_ORDER_ID_REUSED")

        return await self._submit(order, request, at=at)

    async def _duplicate(
        self, request: ExecutionRequest, existing: Order | None
    ) -> ExecutionResult:
        """Reponse a un rejeu (EXEC-008).

        Le rejeu rend le **meme** resultat que l'appel initial, `position_id`
        compris : un appelant qui retente apres un redemarrage doit retrouver
        sa position, faute de quoi il verrait « accepte, mais aucune position »
        et pourrait conclure a tort qu'il reste quelque chose a faire.
        """
        position_id: UUID | None = None
        if existing is not None and existing.broker_position_id is not None:
            position = await self._repository.find_position_by_broker_id(
                existing.broker_position_id
            )
            position_id = position.id if position is not None else None

        return ExecutionResult(
            execution_request_id=request.execution_request_id,
            outcome=ExecutionOutcome.DUPLICATE,
            accepted=existing is not None and existing.status is OrderStatus.FILLED,
            reason="DUPLICATE_EXECUTION_REQUEST",
            order=existing,
            position_id=position_id,
            gateway_version=GATEWAY_VERSION,
        )

    async def _submit(
        self, order: Order, request: ExecutionRequest, *, at: datetime
    ) -> ExecutionResult:
        """Envoie l'ordre au broker et traite les trois issues possibles."""
        broker_request = BrokerOrderRequest(
            client_order_id=order.client_order_id,
            pair=order.pair,
            side=order.side,
            order_type=order.order_type,
            quantity=order.quantity,
            requested_price=order.requested_price,
            stop=order.stop,
            target=order.target,
        )
        order = order.model_copy(update={"status": OrderStatus.SUBMITTED, "submitted_at": at})
        await self._repository.update_order(order)

        try:
            broker_order = await self._broker.place_order(broker_request)
        except OrderRejected as exc:
            rejected = order.model_copy(
                update={"status": OrderStatus.REJECTED, "reject_reason": exc.reason}
            )
            await self._repository.update_order(rejected)
            _logger.warning(
                "ordre refuse par le broker",
                client_order_id=order.client_order_id,
                reason=exc.reason,
            )
            return ExecutionResult(
                execution_request_id=request.execution_request_id,
                outcome=ExecutionOutcome.REJECTED,
                accepted=False,
                reason="BROKER_REJECTED",
                rejected_codes=["BROKER_REJECTED"],
                failed_rules=[CODE_TO_RULE["BROKER_REJECTED"]],
                order=rejected,
                gateway_version=GATEWAY_VERSION,
            )
        except (BrokerUnavailable, DuplicateClientOrderId) as exc:
            # Issue indeterminee : l'ordre est peut-etre passe. On ne rejoue
            # jamais, on marque pour reconciliation (PLAN sections 64-65).
            unknown = order.model_copy(
                update={
                    "status": OrderStatus.UNKNOWN,
                    "needs_reconciliation": True,
                    "reject_reason": type(exc).__name__,
                }
            )
            await self._repository.update_order(unknown)
            _logger.error(
                "issue broker inconnue : reconciliation requise",
                client_order_id=order.client_order_id,
                error_type=type(exc).__name__,
            )
            return ExecutionResult(
                execution_request_id=request.execution_request_id,
                outcome=ExecutionOutcome.FAILED,
                accepted=False,
                reason="BROKER_UNAVAILABLE",
                rejected_codes=["BROKER_UNAVAILABLE"],
                failed_rules=[CODE_TO_RULE["BROKER_UNAVAILABLE"]],
                order=unknown,
                gateway_version=GATEWAY_VERSION,
            )

        # L'ordre est enregistre chez le broker : le risque est reserve.
        await self._risk.order_placed(
            order_id=order.client_order_id,
            risk_pct=request.approval.risk_pct,
            now=at,
        )

        if broker_order.status is not OrderStatus.FILLED:
            pending = order.model_copy(
                update={
                    "status": broker_order.status,
                    "broker_order_id": broker_order.broker_order_id,
                }
            )
            await self._repository.update_order(pending)
            return ExecutionResult(
                execution_request_id=request.execution_request_id,
                outcome=ExecutionOutcome.EXECUTED,
                accepted=True,
                reason="ORDER_SUBMITTED",
                order=pending,
                gateway_version=GATEWAY_VERSION,
            )

        return await self._on_filled(order, broker_order, request, at=at)

    async def _on_filled(
        self,
        order: Order,
        broker_order: BrokerOrder,
        request: ExecutionRequest,
        *,
        at: datetime,
    ) -> ExecutionResult:
        """Enregistre le fill, cree la position, controle le slippage."""
        if broker_order.filled_price is None:  # pragma: no cover - garde-fou
            msg = "fill sans prix : reponse broker incoherente"
            raise RuntimeError(msg)
        filled_price = broker_order.filled_price
        broker_order_id = broker_order.broker_order_id
        broker_position_id = broker_order.broker_position_id

        adverse = filled_price.value - order.requested_price.value
        if order.direction is Direction.SHORT:
            adverse = -adverse
        breach = not request.approval.accepts_entry(filled_price)

        filled = order.model_copy(
            update={
                "status": OrderStatus.FILLED,
                "filled_price": filled_price,
                "filled_quantity": order.quantity,
                "filled_at": at,
                "broker_order_id": broker_order_id,
                "broker_position_id": broker_position_id,
                "slippage": adverse,
                "slippage_breach": breach,
            }
        )
        await self._repository.update_order(filled)

        position = Position(
            source="execution-gateway",
            correlation_id=request.correlation_id,
            decision_id=request.decision_id,
            pair=order.pair,
            direction=order.direction,
            state=PositionState.OPEN,
            quantity=order.quantity,
            requested_entry=order.requested_price,
            filled_entry=filled_price,
            stop=order.stop,
            target=order.target,
            broker_position_id=broker_position_id,
            client_order_id=order.client_order_id,
            opened_at=at,
            slippage=adverse,
        )
        await self._repository.insert_position(position)
        await self._risk.order_filled(order_id=order.client_order_id, now=at)

        if breach:
            # Slippage extreme : declencheur de kill switch (MASTER §24).
            await self._risk.set_kill_switch(
                engaged=True,
                reason=(
                    f"SLIPPAGE_BREACH sur {order.client_order_id} : fill "
                    f"{filled_price} hors bande approuvee"
                ),
                now=at,
            )
            _logger.critical(
                "fill hors de la bande approuvee",
                client_order_id=order.client_order_id,
                filled_price=str(filled_price),
                entry_min=str(request.approval.entry_min),
                entry_max=str(request.approval.entry_max),
            )

        _logger.info(
            "ordre execute",
            client_order_id=order.client_order_id,
            pair=str(order.pair),
            quantity=str(order.quantity),
            filled_price=str(filled_price),
            slippage=str(adverse),
        )
        return ExecutionResult(
            execution_request_id=request.execution_request_id,
            outcome=ExecutionOutcome.EXECUTED,
            accepted=True,
            reason="ORDER_FILLED",
            order=filled,
            position_id=position.id,
            gateway_version=GATEWAY_VERSION,
        )

    # -- Modification ----------------------------------------------------

    async def modify(
        self, request: ModificationRequest, *, now: datetime | None = None
    ) -> ExecutionResult:
        """Modifie stop et/ou target d'une position ouverte (PLAN section 97).

        Aucune quantite n'est modifiable : le pyramiding est interdit
        (EXEC-015). Un stop ne peut jamais s'eloigner (EXEC-014).
        """
        at = now or utc_now()
        gate = self._check_write_gates()
        if gate is not None:
            return self._refuse_simple(request.modification_id, gate)

        position = await self._repository.get_position(request.position_id)
        if position is None:
            return self._refuse_simple(request.modification_id, "POSITION_NOT_FOUND")
        if position.state is not PositionState.OPEN:
            return self._refuse_simple(request.modification_id, "POSITION_ALREADY_CLOSED")

        if request.new_stop is not None and position.stop is not None:
            allowed = stop_modification_allowed(
                direction=position.direction,
                initial_stop=position.stop,
                new_stop=request.new_stop,
            )
            if not allowed:
                _logger.warning(
                    "eloignement de stop refuse",
                    position_id=str(position.id),
                    current_stop=str(position.stop),
                    requested_stop=str(request.new_stop),
                )
                return self._refuse_simple(request.modification_id, "STOP_WIDENING_REFUSED")

        broker_position_id = position.broker_position_id
        if broker_position_id is None:  # pragma: no cover - garde-fou
            return self._refuse_simple(request.modification_id, "POSITION_NOT_FOUND")

        try:
            if request.new_stop is not None:
                await self._broker.modify_stop(broker_position_id, request.new_stop)
            if request.new_target is not None:
                await self._broker.modify_target(broker_position_id, request.new_target)
        except (BrokerUnavailable, UnknownPosition) as exc:
            _logger.error("modification impossible", error_type=type(exc).__name__)
            return self._refuse_simple(request.modification_id, "BROKER_UNAVAILABLE")

        updated = position.model_copy(
            update={
                "stop": request.new_stop or position.stop,
                "target": request.new_target or position.target,
                "updated_at": at,
            }
        )
        await self._repository.update_position(updated)
        _logger.info(
            "position modifiee",
            position_id=str(position.id),
            new_stop=str(request.new_stop) if request.new_stop else None,
            new_target=str(request.new_target) if request.new_target else None,
        )
        return ExecutionResult(
            execution_request_id=request.modification_id,
            outcome=ExecutionOutcome.EXECUTED,
            accepted=True,
            reason="POSITION_MODIFIED",
            position_id=updated.id,
            gateway_version=GATEWAY_VERSION,
        )

    # -- Cloture ---------------------------------------------------------

    async def close(self, request: CloseRequest, *, now: datetime | None = None) -> ExecutionResult:
        """Ferme une position (PLAN section 98).

        Aucun jeton n'est exige : une cloture reduit le risque. En revanche
        elle doit etre idempotente — aucune double cloture (EXEC-016).
        """
        at = now or utc_now()
        gate = self._check_write_gates()
        if gate is not None:
            return self._refuse_simple(request.close_request_id, gate)

        position = await self._repository.get_position(request.position_id)
        if position is None:
            return self._refuse_simple(request.close_request_id, "POSITION_NOT_FOUND")
        if position.state is not PositionState.OPEN:
            return ExecutionResult(
                execution_request_id=request.close_request_id,
                outcome=ExecutionOutcome.DUPLICATE,
                accepted=False,
                reason="POSITION_ALREADY_CLOSED",
                position_id=position.id,
                gateway_version=GATEWAY_VERSION,
            )

        broker_position_id = position.broker_position_id
        if broker_position_id is None:  # pragma: no cover - garde-fou
            return self._refuse_simple(request.close_request_id, "POSITION_NOT_FOUND")

        try:
            closed = await self._broker.close_position(broker_position_id)
        except (BrokerUnavailable, UnknownPosition) as exc:
            _logger.error("cloture impossible", error_type=type(exc).__name__)
            return self._refuse_simple(request.close_request_id, "BROKER_UNAVAILABLE")

        return await self._record_closure(position, closed.realized_pnl, at=at)

    async def _record_closure(
        self, position: Position, realized_pnl: Money | None, *, at: datetime
    ) -> ExecutionResult:
        """Enregistre la cloture locale et met a jour l'etat du risque."""
        pnl = realized_pnl or Money(amount=Decimal(0), currency="EUR")
        closed_position = position.model_copy(
            update={
                "state": PositionState.CLOSED,
                "closed_at": at,
                "realized_pnl": pnl,
                "updated_at": at,
            }
        )
        await self._repository.update_position(closed_position)
        await self._risk.position_closed(
            position_id=position.client_order_id or str(position.id),
            realized_pnl=pnl,
            now=at,
        )
        _logger.info(
            "position cloturee",
            position_id=str(position.id),
            realized_pnl=str(pnl.amount),
        )
        return ExecutionResult(
            execution_request_id=position.id,
            outcome=ExecutionOutcome.EXECUTED,
            accepted=True,
            reason="POSITION_CLOSED",
            position_id=position.id,
            gateway_version=GATEWAY_VERSION,
        )

    async def record_broker_closure(
        self, broker_position_id: str, realized_pnl: Money | None, *, now: datetime | None = None
    ) -> ExecutionResult | None:
        """Enregistre une cloture initiee par le broker (stop ou target).

        Appelee par le Watcher (phase 9) sur `STOP_HIT` / `TP_HIT`. Idempotente :
        une position deja cloturee localement n'est pas comptee deux fois.
        """
        at = now or utc_now()
        position = await self._repository.find_position_by_broker_id(broker_position_id)
        if position is None or position.state is not PositionState.OPEN:
            return None
        return await self._record_closure(position, realized_pnl, at=at)

    # -- Controles -------------------------------------------------------

    def _signing_key(self) -> SecretStr:
        key = self._settings.execution_signing_key
        if key is None:  # pragma: no cover - garde par _check_gates
            msg = "cle de signature absente"
            raise RuntimeError(msg)
        return key

    def _check_write_gates(self) -> str | None:
        """Controles communs a toute ecriture broker."""
        if self._settings.execution_signing_key is None:
            return "SIGNING_KEY_MISSING"
        if self._broker.environment is not BrokerEnvironment.DEMO:
            return "BROKER_ENVIRONMENT_REFUSED"
        safety = evaluate_trading_safety(self._settings)
        if not safety.broker_writes_allowed:
            return "WRITES_NOT_ALLOWED"
        return None

    def _check_gates(self, request: ExecutionRequest) -> str | None:
        gate = self._check_write_gates()
        if gate is not None:
            return gate
        if (
            self._settings.trading_mode is TradingMode.DEMO_MANUAL_APPROVAL
            and not request.human_approved
        ):
            return "HUMAN_APPROVAL_REQUIRED"
        return None

    def _refuse(self, request: ExecutionRequest, code: str) -> ExecutionResult:
        return ExecutionResult(
            execution_request_id=request.execution_request_id,
            outcome=ExecutionOutcome.REJECTED,
            accepted=False,
            reason=code,
            rejected_codes=[code],
            failed_rules=[CODE_TO_RULE[code]] if code in CODE_TO_RULE else [],
            gateway_version=GATEWAY_VERSION,
        )

    def _refuse_simple(self, request_id: UUID, code: str) -> ExecutionResult:
        return ExecutionResult(
            execution_request_id=request_id,
            outcome=ExecutionOutcome.REJECTED,
            accepted=False,
            reason=code,
            rejected_codes=[code],
            failed_rules=[CODE_TO_RULE[code]] if code in CODE_TO_RULE else [],
            gateway_version=GATEWAY_VERSION,
        )
