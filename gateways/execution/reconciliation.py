"""Reconciliation positions locales / positions broker (PLAN section 65).

    « Incoherence critique : KILL_SWITCH »

Toute divergence est traitee comme critique : « position not reconciled »
figure parmi les conditions d'echec immediat (PLAN section 136) et
« unknown exposure » parmi les declencheurs du kill switch (MASTER §24). La
reparation automatique d'un ecart de stop ou de target serait une decision
metier : elle n'est pas prise ici (backlog P5-003).

Le broker est la **verite de reference** : c'est lui qui detient les
positions reelles. Le systeme local s'aligne, jamais l'inverse.
"""

from datetime import datetime
from decimal import Decimal

from domain.clock import utc_now
from domain.enums import DiscrepancyKind
from domain.models import BrokerPosition, Position, PositionDiscrepancy, ReconciliationReport
from gateways.execution.versions import GATEWAY_VERSION
from infrastructure.broker import BrokerAdapter, BrokerUnavailable
from infrastructure.execution.repository import ExecutionRepository
from infrastructure.logging import get_logger
from infrastructure.risk import RiskService

_logger = get_logger("execution-gateway.reconciliation")


def compare_positions(
    local: list[Position], broker: list[BrokerPosition]
) -> list[PositionDiscrepancy]:
    """Compare deux inventaires de positions ouvertes.

    Detecte les cinq ecarts du document : missing local, missing broker,
    quantity mismatch, stop mismatch, target mismatch.
    """
    discrepancies: list[PositionDiscrepancy] = []
    by_broker_id = {p.broker_position_id: p for p in broker}
    local_by_broker_id = {
        position.broker_position_id: position
        for position in local
        if position.broker_position_id is not None
    }

    for broker_id in sorted(by_broker_id.keys() - local_by_broker_id.keys()):
        remote = by_broker_id[broker_id]
        discrepancies.append(
            PositionDiscrepancy(
                kind=DiscrepancyKind.MISSING_LOCAL,
                pair=remote.pair,
                broker_position_id=broker_id,
                broker_value=str(remote.quantity),
                detail=(
                    f"position {broker_id} ouverte chez le broker mais inconnue "
                    "localement : exposition non maitrisee"
                ),
            )
        )

    for broker_id in sorted(local_by_broker_id.keys() - by_broker_id.keys()):
        position = local_by_broker_id[broker_id]
        discrepancies.append(
            PositionDiscrepancy(
                kind=DiscrepancyKind.MISSING_BROKER,
                pair=position.pair,
                position_id=position.id,
                broker_position_id=broker_id,
                local_value=str(position.quantity),
                detail=(
                    f"position {broker_id} ouverte localement mais absente du "
                    "broker : cloture non enregistree ou ordre perdu"
                ),
            )
        )

    for broker_id in sorted(by_broker_id.keys() & local_by_broker_id.keys()):
        remote = by_broker_id[broker_id]
        position = local_by_broker_id[broker_id]
        discrepancies.extend(_compare_one(position, remote))

    return discrepancies


def _compare_one(position: Position, remote: BrokerPosition) -> list[PositionDiscrepancy]:
    found: list[PositionDiscrepancy] = []

    if position.quantity != remote.quantity:
        found.append(
            PositionDiscrepancy(
                kind=DiscrepancyKind.QUANTITY_MISMATCH,
                pair=position.pair,
                position_id=position.id,
                broker_position_id=remote.broker_position_id,
                local_value=str(position.quantity),
                broker_value=str(remote.quantity),
                detail="quantite locale differente de la quantite broker",
            )
        )

    for kind, local_price, remote_price, label in (
        (DiscrepancyKind.STOP_MISMATCH, position.stop, remote.stop, "stop"),
        (DiscrepancyKind.TARGET_MISMATCH, position.target, remote.target, "target"),
    ):
        local_value: Decimal | None = local_price.value if local_price else None
        remote_value: Decimal | None = remote_price.value if remote_price else None
        if local_value != remote_value:
            found.append(
                PositionDiscrepancy(
                    kind=kind,
                    pair=position.pair,
                    position_id=position.id,
                    broker_position_id=remote.broker_position_id,
                    local_value=str(local_value) if local_value is not None else None,
                    broker_value=str(remote_value) if remote_value is not None else None,
                    detail=f"{label} local different du {label} broker",
                )
            )

    return found


class ReconciliationService:
    """Compare l'etat local et l'etat broker, escalade en cas d'ecart."""

    def __init__(
        self,
        repository: ExecutionRepository,
        broker: BrokerAdapter,
        risk: RiskService,
    ) -> None:
        self._repository = repository
        self._broker = broker
        self._risk = risk

    async def reconcile(self, *, now: datetime | None = None) -> ReconciliationReport:
        """Execute une reconciliation complete.

        Un broker injoignable est lui-meme une incoherence : on ne peut pas
        affirmer que l'exposition est maitrisee, donc kill switch
        (MASTER section 24 : « broker disconnected »).
        """
        at = now or utc_now()
        local = await self._repository.list_open_positions()

        try:
            remote = await self._broker.get_positions()
        except BrokerUnavailable as exc:
            _logger.error("broker injoignable a la reconciliation", error_type=type(exc).__name__)
            await self._engage("BROKER_DISCONNECTED : exposition non verifiable", now=at)
            return ReconciliationReport(
                checked_at=at,
                local_open_positions=len(local),
                broker_open_positions=0,
                broker_reachable=False,
                kill_switch_engaged=True,
                gateway_version=GATEWAY_VERSION,
            )

        discrepancies = compare_positions(local, remote)

        # Un ordre reste sans issue connue : l'exposition est incertaine.
        unresolved = await self._repository.list_orders_needing_reconciliation()
        if unresolved:
            _logger.error("ordres a issue inconnue", count=len(unresolved))

        critical = bool(discrepancies) or bool(unresolved)
        if critical:
            reasons = ", ".join(sorted({d.kind.value for d in discrepancies}))
            if unresolved:
                reasons = f"{reasons + ', ' if reasons else ''}UNKNOWN_ORDER_OUTCOME"
            await self._engage(f"RECONCILIATION_MISMATCH : {reasons}", now=at)
            _logger.critical(
                "reconciliation en echec",
                discrepancies=[d.kind.value for d in discrepancies],
                unresolved_orders=len(unresolved),
            )
        else:
            _logger.info(
                "reconciliation coherente",
                local_positions=len(local),
                broker_positions=len(remote),
            )

        return ReconciliationReport(
            checked_at=at,
            local_open_positions=len(local),
            broker_open_positions=len(remote),
            discrepancies=discrepancies,
            kill_switch_engaged=critical,
            broker_reachable=True,
            gateway_version=GATEWAY_VERSION,
        )

    async def _engage(self, reason: str, *, now: datetime) -> None:
        await self._risk.set_kill_switch(engaged=True, reason=reason, now=now)
