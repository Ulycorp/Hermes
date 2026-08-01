"""Flat Manager (plan sections 14.3 et 14.4).

    21h30 -> blocage des nouvelles entrees
    22h30 -> pre-reconciliation
    22h45 -> fermeture
    22h50 -> verification du flat

    Vendredi : 20h45 pre-reconciliation, 21h00 fermeture.

Le flat quotidien elimine d'un coup le risque de week-end, le swap et les
positions heritees. Son echec est un incident majeur, pas un contretemps :
il engage le kill switch (section 14.3, ROUTINE-022).

**Le chemin vers le broker n'est pas raccourci.** Chaque fermeture passe par
`RiskService.evaluate_closure` puis `ExecutionGateway.close` : c'est
l'invariant 4 du projet, et l'urgence de 22h45 ne le suspend pas. Le Risk
Engine n'oppose d'ailleurs aucune contrainte de budget a une cloture — elle
reduit toujours le risque — mais il verifie que la position existe et
qu'aucune cloture n'est deja en cours, ce qui est exactement ce dont une
sequence a retry a besoin pour ne pas fermer deux fois.

Le retry est **borne** et sans temporisation : le flat court apres une
echeance, pas apres un delai de courtoisie. A chaque tentative l'inventaire
est relu, de sorte qu'une position fermee entre-temps n'est pas retentee.
"""

from datetime import date, datetime
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from domain.clock import utc_now
from domain.enums import CloseReason, FlatOutcome, OrderStatus, PositionState
from domain.models import (
    CloseProposal,
    CloseRequest,
    FlatOperation,
    Order,
    Position,
    ReconciliationReport,
    TradingDay,
)
from engines.calendar import TradingCalendarService
from gateways.execution import ExecutionGateway, ReconciliationService
from infrastructure.execution import ExecutionRepository
from infrastructure.logging import get_logger
from infrastructure.risk import RiskService

_logger = get_logger("flat-manager")

#: Provenance inscrite sur les `FlatOperation`.
SOURCE = "flat-manager"


class PendingOrderCanceller(Protocol):
    """Annulation d'un ordre en attente chez le broker.

    Port etroit et **volontairement externe** : seul l'Execution Gateway a le
    droit d'ecrire chez le broker (invariant 4), et le Flat Manager ne doit
    pas pouvoir contourner ce chemin. Tant qu'aucune implementation n'est
    branchee, un ordre en attente a 22h45 est une anomalie declaree, jamais
    une annulation improvisee.
    """

    async def cancel(self, order: Order, *, now: datetime) -> bool: ...


class FlatManagerConfig(BaseModel):
    """Reglages du Flat Manager. Aucun ne vient d'un document metier."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: Tentatives de fermeture d'une meme sequence, bornes (section 14.3).
    max_attempts: int = Field(default=3, ge=1, le=10)
    #: Engager le kill switch quand le flat echoue. Le document l'impose ;
    #: le reglage n'existe que pour les simulations de rejeu, ou aucun etat
    #: reel ne doit etre verrouille.
    kill_switch_on_failure: bool = True


class FlatManager:
    """Ferme la journee : reconcilier, annuler, fermer, verifier, alerter."""

    def __init__(
        self,
        calendar: TradingCalendarService,
        risk: RiskService,
        gateway: ExecutionGateway,
        executions: ExecutionRepository,
        *,
        config: FlatManagerConfig | None = None,
        reconciliation: ReconciliationService | None = None,
        canceller: PendingOrderCanceller | None = None,
    ) -> None:
        self._calendar = calendar
        self._risk = risk
        self._gateway = gateway
        self._executions = executions
        self._config = config or FlatManagerConfig()
        self._reconciliation = reconciliation
        self._canceller = canceller

    # -- Jalons ----------------------------------------------------------

    def pre_flat_due(self, at: datetime) -> bool:
        """22h30 (vendredi 20h45) : l'heure de la pre-reconciliation est-elle passee ?"""
        trading_date = self._calendar.trading_day_id(at)
        return at >= self._calendar.pre_flat(trading_date)

    def flat_due(self, at: datetime) -> bool:
        """22h45 (vendredi 21h00) : l'heure de la fermeture est-elle passee ?"""
        trading_date = self._calendar.trading_day_id(at)
        return at >= self._calendar.flat_deadline(trading_date)

    def verification_due(self, at: datetime) -> bool:
        """22h50 : l'heure de la verification du flat est-elle passee ?"""
        trading_date = self._calendar.trading_day_id(at)
        return at >= self._verification_instant(trading_date)

    def _verification_instant(self, trading_date: date) -> datetime:
        """Instant de verification, cinq minutes apres le flat par defaut.

        Le vendredi, le calendrier avance flat et verification ensemble : la
        verification garde donc le meme ecart au flat que les autres jours.
        """
        config = self._calendar.config
        standard_flat = self._calendar.at_local(trading_date, config.mandatory_flat)
        verification = self._calendar.at_local(trading_date, config.flat_verification)
        return self._calendar.flat_deadline(trading_date) + (verification - standard_flat)

    # -- Pre-reconciliation ----------------------------------------------

    async def pre_reconcile(self, *, now: datetime | None = None) -> ReconciliationReport | None:
        """Pre-reconciliation de 22h30 (section 14.4).

        Fermer un inventaire faux est pire que ne rien fermer : on croirait
        avoir solde une exposition qui n'existe pas et on laisserait courir
        celle qu'on ignore. Un ecart engage deja le kill switch cote
        `ReconciliationService` ; la sequence de flat continue malgre tout,
        parce que fermer reduit le risque dans tous les cas.
        """
        if self._reconciliation is None:
            _logger.error("pre-reconciliation impossible : aucun service configure")
            return None
        at = now or utc_now()
        report = await self._reconciliation.reconcile(now=at)
        if report.discrepancies or not report.broker_reachable:
            _logger.critical(
                "pre-reconciliation en ecart avant le flat",
                discrepancies=[d.kind.value for d in report.discrepancies],
                broker_reachable=report.broker_reachable,
            )
        return report

    # -- Sequence complete -----------------------------------------------

    async def run(self, *, now: datetime, trading_day: TradingDay) -> FlatOperation:
        """Execute la sequence de flat de bout en bout (section 14.3).

        Ordre : pre-reconciliation, annulation des ordres en attente,
        fermeture des positions via Risk Engine puis Gateway, verification
        des fills, retry borne, alerte, kill switch en cas d'echec.
        """
        deadline = self._calendar.flat_deadline(trading_day.trading_date)
        failures: list[str] = []

        await self._reconcile_before(now=now, failures=failures)
        positions_before = len(await self._open_positions())
        cancelled = await self._cancel_pending(now=now, failures=failures)

        attempts = 0
        remaining = positions_before
        for attempt in range(1, self._config.max_attempts + 1):
            open_positions = await self._open_positions()
            remaining = len(open_positions)
            if not open_positions:
                break
            attempts = attempt
            for position in open_positions:
                await self._close_one(position, now=now, failures=failures)
            remaining = len(await self._open_positions())
            if not remaining:
                break

        outcome = self._outcome(before=positions_before, after=remaining)
        engaged = await self._escalate(
            outcome, failures=failures, remaining=remaining, now=now, deadline=deadline
        )

        operation = FlatOperation(
            source=SOURCE,
            correlation_id=trading_day.correlation_id,
            trading_day_id=trading_day.id,
            trading_date=trading_day.trading_date,
            deadline=deadline,
            started_at=now,
            completed_at=now,
            outcome=outcome.value,
            positions_before=positions_before,
            positions_after=remaining,
            orders_cancelled=cancelled,
            attempts=max(1, attempts),
            failures=tuple(failures),
            kill_switch_engaged=engaged,
        )
        _logger.info(
            "sequence de flat terminee",
            trading_date=trading_day.trading_date.isoformat(),
            outcome=outcome.value,
            positions_before=positions_before,
            positions_after=remaining,
            orders_cancelled=cancelled,
            failures=len(failures),
        )
        return operation

    async def verify(
        self, operation: FlatOperation, *, now: datetime | None = None
    ) -> FlatOperation:
        """Verification de 22h50 (section 14.4).

        Relit l'inventaire apres la fermeture. Une position encore ouverte a
        cette heure est une violation du flat : elle engage le kill switch,
        meme si la sequence de 22h45 s'etait declaree propre — le broker fait
        foi, pas notre compte rendu.
        """
        at = now or utc_now()
        remaining = len(await self._open_positions())
        if remaining == operation.positions_after and operation.is_clean:
            return operation

        failures = (*operation.failures, f"VERIFICATION:{remaining} position(s) restante(s)")
        outcome = self._outcome(before=operation.positions_before, after=remaining)
        engaged = operation.kill_switch_engaged
        if remaining and self._config.kill_switch_on_failure:
            await self._risk.set_kill_switch(
                engaged=True,
                reason=f"FLAT_VERIFICATION_FAILED : {remaining} position(s) a {at.isoformat()}",
                now=at,
            )
            engaged = True

        data = operation.model_dump()
        data.update(
            {
                "completed_at": at,
                "outcome": outcome.value,
                "positions_after": remaining,
                "failures": failures,
                "kill_switch_engaged": engaged,
                "version": operation.version + 1,
                "updated_at": at,
            }
        )
        verified = FlatOperation.model_validate(data)
        _logger.critical(
            "verification du flat en echec",
            trading_date=operation.trading_date.isoformat(),
            remaining=remaining,
        )
        return verified

    # -- Etapes ----------------------------------------------------------

    async def _reconcile_before(self, *, now: datetime, failures: list[str]) -> None:
        report = await self.pre_reconcile(now=now)
        if report is None:
            failures.append("PRE_RECONCILIATION_UNAVAILABLE")
            return
        if not report.broker_reachable:
            failures.append("BROKER_UNREACHABLE")
        elif report.discrepancies:
            kinds = ", ".join(sorted({d.kind.value for d in report.discrepancies}))
            failures.append(f"RECONCILIATION_MISMATCH:{kinds}")

    async def _cancel_pending(self, *, now: datetime, failures: list[str]) -> int:
        """Annule les ordres en attente (section 14.3).

        Un ordre en attente qui survit au flat rouvrirait une position la
        nuit, hors de toute surveillance : c'est le scenario que le flat
        existe pour interdire.
        """
        pending = [
            order
            for order in await self._executions.list_orders(active_only=True)
            if not order.status.is_terminal and order.status is not OrderStatus.UNKNOWN
        ]
        unknown = [
            order
            for order in await self._executions.list_orders(active_only=True)
            if order.status is OrderStatus.UNKNOWN
        ]
        if unknown:
            # Issue broker inconnue : jamais rejouee, jamais annulee a
            # l'aveugle (EXEC-012). Elle remonte en anomalie.
            failures.append(f"UNKNOWN_ORDER_OUTCOME:{len(unknown)}")

        if not pending:
            return 0
        if self._canceller is None:
            failures.append(f"PENDING_ORDERS_NOT_CANCELLABLE:{len(pending)}")
            _logger.critical(
                "ordres en attente au flat sans moyen d'annulation",
                count=len(pending),
            )
            return 0

        cancelled = 0
        for order in pending:
            try:
                done = await self._canceller.cancel(order, now=now)
            except Exception as exc:  # noqa: BLE001 - un ordre ne bloque pas les autres
                failures.append(f"CANCEL_FAILED:{order.client_order_id}:{type(exc).__name__}")
                _logger.error(
                    "annulation d'ordre en echec",
                    client_order_id=order.client_order_id,
                    error_type=type(exc).__name__,
                )
                continue
            if done:
                cancelled += 1
                await self._risk.order_cancelled(order_id=order.client_order_id, now=now)
            else:
                failures.append(f"CANCEL_REFUSED:{order.client_order_id}")
        return cancelled

    async def _close_one(self, position: Position, *, now: datetime, failures: list[str]) -> None:
        """Ferme une position par le chemin obligatoire : Risk puis Gateway."""
        proposal = CloseProposal(
            position_id=position.id,
            reason="MANDATORY_FLAT",
            correlation_id=position.correlation_id,
        )
        verdict = self._risk.evaluate_closure(proposal, position)
        if not verdict.approved:
            failures.append(f"RISK_REFUSED:{position.id}:{verdict.reason}")
            _logger.error(
                "cloture de flat refusee par le Risk Engine",
                position_id=str(position.id),
                reason=verdict.reason,
                failed_rules=verdict.failed_rules,
            )
            return

        request = CloseRequest(
            position_id=position.id,
            reason=CloseReason.RISK_EVENT,
            correlation_id=position.correlation_id,
        )
        result = await self._gateway.close(request, now=now)
        if not result.accepted and result.reason != "POSITION_ALREADY_CLOSED":
            failures.append(f"CLOSE_FAILED:{position.id}:{result.reason}")
            _logger.error(
                "cloture de flat refusee par le Gateway",
                position_id=str(position.id),
                reason=result.reason,
            )

    def _outcome(self, *, before: int, after: int) -> FlatOutcome:
        if before == 0:
            return FlatOutcome.NOTHING_TO_CLOSE
        if after == 0:
            return FlatOutcome.CLOSED
        if after < before:
            return FlatOutcome.PARTIAL
        return FlatOutcome.FAILED

    async def _escalate(
        self,
        outcome: FlatOutcome,
        *,
        failures: list[str],
        remaining: int,
        now: datetime,
        deadline: datetime,
    ) -> bool:
        """Alerte et kill switch en cas d'echec (section 14.3).

        Une position qui survit au flat est le seul motif d'escalade
        automatique : les autres anomalies (ordre inconnu, ecart de
        reconciliation) ont deja leur propre escalade en amont et la
        redoubler ne changerait rien a l'etat verrouille.
        """
        if outcome.is_clean:
            return False
        _logger.critical(
            "flat obligatoire non tenu",
            outcome=outcome.value,
            remaining=remaining,
            deadline=deadline.isoformat(),
            failures=failures,
        )
        if not self._config.kill_switch_on_failure:
            return False
        await self._risk.set_kill_switch(
            engaged=True,
            reason=f"FLAT_FAILED : {remaining} position(s) apres {deadline.isoformat()}",
            now=now,
        )
        return True

    async def _open_positions(self) -> list[Position]:
        return [
            position
            for position in await self._executions.list_open_positions()
            if position.state is PositionState.OPEN
        ]


__all__ = ["SOURCE", "FlatManager", "FlatManagerConfig", "PendingOrderCanceller"]
