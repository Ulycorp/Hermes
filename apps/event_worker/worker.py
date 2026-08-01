"""Consommateur d'evenements (PLAN sections 88 et 92).

Le worker est le **seul** composant qui reveille Hermes. Il applique la table
de routage (`policy.py`) et rien d'autre : il ne juge pas, il n'interprete
pas, et il ne contient aucune regle metier.

Garanties :

- **livraison at-least-once** : un evenement traite deux fois ne doit rien
  casser. Les transitions du Risk Engine sont idempotentes par identifiant et
  le pipeline de decision l'est par `decision_id` ;
- **un echec ne perd rien** : l'evenement repasse en `PENDING` puis, apres
  `max_attempts`, en `DEAD_LETTER` — visible, jamais silencieux ;
- **le kill switch ne passe pas par un LLM** (invariant 11) : la politique
  `KILL_SWITCH` appelle directement le Risk Engine.

Le reveil d'Hermes est **facultatif** a la construction : un deploiement en
mode `OBSERVE` peut consommer les evenements sans jamais lancer de cycle
(FONCTIONNEMENT section 42).
"""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from apps.event_worker.policy import CHECKS, ROUTING, DeterministicCheck
from apps.orchestrator.cycle import AnalysisCycle
from domain.clock import utc_now
from domain.enums import EventPolicy, EventStatus, EventType, SetupState
from domain.models import Money, Pair
from gateways.execution import ReconciliationService
from infrastructure.events import EventRepository, StoredEvent
from infrastructure.hermes import SetupRepository, WatchConditionRepository
from infrastructure.logging import get_logger
from infrastructure.metrics import events_backlog, events_processed_total, hermes_wakeups_total
from infrastructure.risk import RiskService

_logger = get_logger("event-worker")


class WorkerConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    batch_size: int = Field(default=20, ge=1, le=500)
    interval_seconds: float = Field(default=5.0, gt=0)
    max_attempts: int = Field(default=5, ge=1)
    #: Reveil d'Hermes autorise. `False` en OBSERVE/SHADOW : les evenements
    #: sont consommes et traces, aucun cycle n'est lance.
    wake_enabled: bool = True


class BatchReport(BaseModel):
    """Compte rendu d'un lot, pour les tests et le dashboard."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    claimed: int = 0
    processed: int = 0
    failed: int = 0
    dead_lettered: int = 0
    wakes: int = 0
    by_policy: dict[str, int] = Field(default_factory=dict)


class WakeHandler(Protocol):
    """Declenche un cycle d'analyse pour une paire."""

    async def __call__(self, pair: Pair, *, trigger: str, now: datetime) -> bool: ...


class CycleWakeHandler:
    """Reveille Hermes via le cycle d'analyse (phases 7-8)."""

    def __init__(self, cycle: AnalysisCycle) -> None:
        self._cycle = cycle

    async def __call__(self, pair: Pair, *, trigger: str, now: datetime) -> bool:
        report = await self._cycle.run(pair, trigger=trigger, now=now)
        return report.decision is not None


class EventWorker:
    """Consomme l'outbox et applique la politique de routage."""

    def __init__(
        self,
        events: EventRepository,
        risk: RiskService,
        *,
        config: WorkerConfig | None = None,
        wake: WakeHandler | None = None,
        reconciliation: ReconciliationService | None = None,
        setups: SetupRepository | None = None,
        watches: WatchConditionRepository | None = None,
    ) -> None:
        self._events = events
        self._risk = risk
        self._config = config or WorkerConfig()
        self._wake = wake
        self._reconciliation = reconciliation
        self._setups = setups
        self._watches = watches

    async def run_once(self, *, now: datetime | None = None) -> BatchReport:
        at = now or utc_now()
        claimed = await self._events.claim_batch(self._config.batch_size, now=at)

        processed = failed = dead = wakes = 0
        by_policy: dict[str, int] = {}

        for event in claimed:
            policy = ROUTING.get(event.type)
            if policy is None:
                # Un evenement non route est une erreur de configuration, pas
                # une donnee a deviner : il part en echec, donc en visible.
                await self._events.mark_failed(
                    event.event_id,
                    f"aucune politique pour {event.type.value}",
                    max_attempts=self._config.max_attempts,
                    now=at,
                )
                failed += 1
                continue

            by_policy[policy.value] = by_policy.get(policy.value, 0) + 1
            try:
                woke = await self._apply(policy, event, at=at)
            except Exception as exc:  # noqa: BLE001 - un evenement ne se perd pas
                status = await self._events.mark_failed(
                    event.event_id,
                    f"{type(exc).__name__}: {exc}",
                    max_attempts=self._config.max_attempts,
                    now=at,
                )
                failed += 1
                if status is EventStatus.DEAD_LETTER:
                    dead += 1
                    _logger.error(
                        "evenement en lettre morte",
                        event_type=event.type.value,
                        event_id=str(event.event_id),
                        error_type=type(exc).__name__,
                    )
                events_processed_total.labels(
                    event_type=event.type.value, policy=policy.value, outcome="failed"
                ).inc()
                continue

            await self._events.mark_processed(event.event_id, now=at)
            processed += 1
            wakes += int(woke)
            events_processed_total.labels(
                event_type=event.type.value, policy=policy.value, outcome="processed"
            ).inc()

        for status, count in (await self._events.count_by_status()).items():
            events_backlog.labels(status=status.value).set(count)

        return BatchReport(
            claimed=len(claimed),
            processed=processed,
            failed=failed,
            dead_lettered=dead,
            wakes=wakes,
            by_policy=by_policy,
        )

    async def run_forever(self, *, stop: asyncio.Event | None = None) -> None:
        _logger.info("event worker demarre", interval=self._config.interval_seconds)
        while stop is None or not stop.is_set():
            try:
                report = await self.run_once()
                if report.claimed:
                    _logger.info(
                        "lot d'evenements traite",
                        claimed=report.claimed,
                        processed=report.processed,
                        failed=report.failed,
                        wakes=report.wakes,
                    )
            except Exception as exc:  # noqa: BLE001 - la boucle survit au lot
                _logger.error("lot d'evenements en echec", error_type=type(exc).__name__)
            await asyncio.sleep(self._config.interval_seconds)
        _logger.info("event worker arrete")

    # ------------------------------------------------------------------ interne

    async def _apply(self, policy: EventPolicy, event: StoredEvent, *, at: datetime) -> bool:
        """Applique une politique. Retourne True si Hermes a ete reveille."""
        match policy:
            case EventPolicy.IGNORE:
                return False
            case EventPolicy.UPDATE_STATE:
                await self._update_state(event, at=at)
                return False
            case EventPolicy.DETERMINISTIC_CHECK:
                await self._deterministic_check(event, at=at)
                return False
            case EventPolicy.KILL_SWITCH:
                await self._engage_kill_switch(event, at=at)
                return False
            case EventPolicy.WAKE_HERMES:
                return await self._wake_hermes(event, at=at)

    async def _update_state(self, event: StoredEvent, *, at: datetime) -> None:
        """Transitions deterministes : aucun LLM (invariant 3).

        Ces transitions sont idempotentes par identifiant cote Risk Engine :
        un evenement rejoue ne double aucun compteur.
        """
        entity = event.envelope.entity_id
        match event.type:
            case EventType.ORDER_FILLED if entity:
                await self._risk.order_filled(order_id=entity, now=at)
            case EventType.POSITION_CLOSED | EventType.STOP_HIT | EventType.TP_HIT if entity:
                pnl = _money_from(event)
                if pnl is not None:
                    await self._risk.position_closed(position_id=entity, realized_pnl=pnl, now=at)
            case EventType.RISK_LIMIT_REACHED:
                # Deja applique par le Risk Engine ; on relit l'etat pour que
                # les metriques et le dashboard soient a jour.
                await self._risk.current_state(now=at)
            case _:
                _logger.info(
                    "UPDATE_STATE sans transition applicable",
                    event_type=event.type.value,
                    entity_id=entity,
                )

    async def _deterministic_check(self, event: StoredEvent, *, at: datetime) -> None:
        check = CHECKS.get(event.type)
        if check is None:
            return
        match check:
            case DeterministicCheck.RECONCILE_BROKER:
                if self._reconciliation is not None:
                    report = await self._reconciliation.reconcile(now=at)
                    _logger.info(
                        "reconciliation declenchee par evenement",
                        event_type=event.type.value,
                        discrepancies=len(report.discrepancies),
                    )
            case DeterministicCheck.EXPIRE_SETUP:
                await self._expire_setup(event)
            case DeterministicCheck.EVALUATE_SPREAD:
                # Le Risk Engine porte deja le refus (RISK-016) : le worker
                # se contente de tracer. Reveiller Hermes n'ajouterait rien
                # (PLAN section 92).
                _logger.warning(
                    "spread anormal : refus porte par le Risk Engine",
                    pair=str(event.envelope.pair) if event.envelope.pair else None,
                )
            case DeterministicCheck.REFRESH_RISK_STATE:
                await self._risk.current_state(now=at)

    async def _expire_setup(self, event: StoredEvent) -> None:
        """Un setup expire est retire et ses conditions desactivees."""
        raw = event.envelope.payload.get("setup_id")
        if not isinstance(raw, str) or self._setups is None:
            return
        setup_id = UUID(raw)
        setup = await self._setups.get(setup_id)
        if setup is not None and setup.state is not SetupState.EXPIRED:
            await self._setups.save(setup.model_copy(update={"state": SetupState.EXPIRED}))
        if self._watches is not None:
            await self._watches.deactivate_for_setup(setup_id)

    async def _engage_kill_switch(self, event: StoredEvent, *, at: datetime) -> None:
        """Kill switch, sans LLM (invariant 11).

        Effet par defaut : `NO_NEW_ORDERS`. Aucune fermeture de position
        n'est declenchee ici — un incident technique ne doit pas pouvoir
        provoquer une liquidation (MASTER section 24).
        """
        reason = f"{event.type.value}: {event.envelope.payload.get('reason', 'evenement critique')}"
        await self._risk.set_kill_switch(engaged=True, reason=reason, now=at)
        _logger.critical(
            "kill switch engage par evenement",
            event_type=event.type.value,
            event_id=str(event.event_id),
        )

    async def _wake_hermes(self, event: StoredEvent, *, at: datetime) -> bool:
        pair = event.envelope.pair
        if self._wake is None or not self._config.wake_enabled or pair is None:
            _logger.info(
                "reveil non effectue",
                event_type=event.type.value,
                reason=(
                    "desactive" if not self._config.wake_enabled else "pas de handler ou de paire"
                ),
            )
            return False
        outcome = await self._wake(pair, trigger=event.type.value, now=at)
        hermes_wakeups_total.labels(
            event_type=event.type.value, outcome="decided" if outcome else "no_decision"
        ).inc()
        return outcome


def _money_from(event: StoredEvent) -> Money | None:
    """PnL realise porte par l'evenement, s'il est present et exploitable."""
    amount = event.envelope.payload.get("realized_pnl")
    currency = event.envelope.payload.get("currency")
    if amount is None or not isinstance(currency, str):
        return None
    try:
        return Money.of(str(amount), currency)
    except (ValueError, ArithmeticError):  # pragma: no cover - donnee corrompue
        return None


WakeCallable = Callable[..., Awaitable[bool]]

__all__ = [
    "BatchReport",
    "CycleWakeHandler",
    "EventWorker",
    "WakeHandler",
    "WorkerConfig",
]
