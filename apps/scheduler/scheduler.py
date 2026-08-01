"""Scheduler (MASTER section 15, FONCTIONNEMENT section 8).

L'audit de la phase 0 a etabli que le framework n'offre **aucune primitive de
planification** (`cron / scheduler` : `NOT_SUPPORTED`). Ce service est donc un
processus Python autonome, redemarre par systemd — ce qui est aussi ce
qu'exigent les invariants : le reveil d'Hermes ne peut pas dependre d'une
session Hermes vivante (invariant 6), et le kill switch ne peut pas dependre
du framework (invariant 11).

Quatre taches periodiques, toutes **deterministes** :

1. **reset journalier** (sheet section 4) : relire l'etat du Risk Engine a
   l'heure de bascule. Le reset lui-meme est paresseux et atomique cote
   moteur ; le scheduler ne fait que le provoquer a l'heure dite ;
2. **reconciliation** (PLAN section 65) : comparer local et broker a
   intervalle regulier — c'est la tache que le rapport de phase 5 signalait
   comme manquante (P5-001) ;
3. **peremption des setups** (RISK-025) : emettre `SETUP_EXPIRED` pour les
   setups depasses ;
4. **cycle journalier** (FONCTIONNEMENT section 8) : declencher l'analyse
   des paires suivies a heure fixe.

Le scheduler **n'appelle jamais le broker en ecriture** et ne decide rien :
il declenche des composants qui, eux, portent leurs propres controles.
"""

import asyncio
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from domain.clock import utc_now
from domain.enums import EventSeverity, EventType, SetupState
from domain.models import EventEnvelope, Pair
from gateways.execution import ReconciliationService
from infrastructure.events import EventRepository
from infrastructure.hermes import SetupRepository
from infrastructure.logging import get_logger
from infrastructure.risk import RiskService

_logger = get_logger("scheduler")


class SchedulerConfig(BaseModel):
    """Reglages du scheduler. Aucun ne vient d'un document metier."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tick_seconds: float = Field(default=60.0, gt=0)
    #: Heure UTC du cycle journalier d'analyse (FONCTIONNEMENT section 8).
    daily_cycle_hour_utc: int = Field(default=7, ge=0, le=23)
    #: Periode de reconciliation broker (P5-001).
    reconcile_every_minutes: int = Field(default=15, ge=1)
    #: Periode de balayage des setups perimes.
    expiry_sweep_minutes: int = Field(default=5, ge=1)
    #: Paires suivies par le cycle journalier.
    pairs: tuple[Pair, ...] = ()
    #: Declenchement du cycle journalier. `False` tant qu'aucune invocation
    #: reelle n'a ete validee (P7-001).
    daily_cycle_enabled: bool = False


class TickReport(BaseModel):
    """Ce qui a ete declenche pendant un tick."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    at: datetime
    daily_reset: bool = False
    reconciled: bool = False
    discrepancies: int = 0
    setups_expired: int = 0
    cycles_triggered: int = 0


class CycleTrigger(Protocol):
    """Declenche un cycle d'analyse (le scheduler ne connait pas Hermes)."""

    async def __call__(self, pair: Pair, *, trigger: str, now: datetime) -> bool: ...


class Scheduler:
    """Taches periodiques du systeme."""

    def __init__(
        self,
        risk: RiskService,
        events: EventRepository,
        *,
        config: SchedulerConfig | None = None,
        reconciliation: ReconciliationService | None = None,
        setups: SetupRepository | None = None,
        trigger: CycleTrigger | None = None,
    ) -> None:
        self._risk = risk
        self._events = events
        self._config = config or SchedulerConfig()
        self._reconciliation = reconciliation
        self._setups = setups
        self._trigger = trigger
        self._last_reconcile: datetime | None = None
        self._last_sweep: datetime | None = None
        self._last_daily_cycle: date | None = None

    async def tick(self, *, now: datetime | None = None) -> TickReport:
        at = now or utc_now()
        reset = await self._daily_reset(at)
        reconciled, discrepancies = await self._reconcile(at)
        expired = await self._sweep_expired_setups(at)
        cycles = await self._daily_cycle(at)
        return TickReport(
            at=at,
            daily_reset=reset,
            reconciled=reconciled,
            discrepancies=discrepancies,
            setups_expired=expired,
            cycles_triggered=cycles,
        )

    async def run_forever(self, *, stop: asyncio.Event | None = None) -> None:
        _logger.info("scheduler demarre", tick=self._config.tick_seconds)
        while stop is None or not stop.is_set():
            try:
                await self.tick()
            except Exception as exc:  # noqa: BLE001 - le scheduler ne meurt pas
                # Meme discipline que le Watcher : le scheduler survit a une
                # panne de dependance et reessaie au tick suivant.
                _logger.error("tick de scheduler en echec", error_type=type(exc).__name__)
            await asyncio.sleep(self._config.tick_seconds)
        _logger.info("scheduler arrete")

    # ------------------------------------------------------------------ taches

    async def _daily_reset(self, at: datetime) -> bool:
        """Provoque la relecture de l'etat journalier.

        Le reset est paresseux et atomique cote Risk Engine (RISK-028) : le
        scheduler ne recalcule rien, il declenche seulement la bascule a
        l'heure dite pour qu'elle n'attende pas la premiere evaluation.
        """
        state = await self._risk.current_state(now=at)
        return state.business_date == at.date()

    async def _reconcile(self, at: datetime) -> tuple[bool, int]:
        if self._reconciliation is None:
            return (False, 0)
        due = self._last_reconcile is None or at - self._last_reconcile >= timedelta(
            minutes=self._config.reconcile_every_minutes
        )
        if not due:
            return (False, 0)
        self._last_reconcile = at
        report = await self._reconciliation.reconcile(now=at)
        if report.discrepancies:
            _logger.critical(
                "reconciliation periodique en echec",
                discrepancies=[d.kind.value for d in report.discrepancies],
            )
        return (True, len(report.discrepancies))

    async def _sweep_expired_setups(self, at: datetime) -> int:
        """Emet `SETUP_EXPIRED` pour les setups depasses (RISK-025)."""
        if self._setups is None:
            return 0
        due = self._last_sweep is None or at - self._last_sweep >= timedelta(
            minutes=self._config.expiry_sweep_minutes
        )
        if not due:
            return 0
        self._last_sweep = at

        emitted = 0
        for state in (SetupState.TECHNICAL_WAIT, SetupState.READY_FOR_REVIEW):
            for setup in await self._setups.list_by_state(state):
                if setup.expires_at is None or at < setup.expires_at:
                    continue
                published = await self._events.publish(
                    EventEnvelope(
                        type=EventType.SETUP_EXPIRED,
                        severity=EventSeverity.WARNING,
                        entity_id=str(setup.id),
                        pair=setup.pair,
                        occurred_at=setup.expires_at,
                        source="scheduler",
                        payload={
                            "setup_id": str(setup.id),
                            "expired_at": setup.expires_at.isoformat(),
                        },
                    )
                )
                emitted += int(published)
        return emitted

    async def _daily_cycle(self, at: datetime) -> int:
        """Declenche l'analyse des paires suivies, une fois par journee."""
        if not self._config.daily_cycle_enabled or self._trigger is None:
            return 0
        if at.hour < self._config.daily_cycle_hour_utc:
            return 0
        if self._last_daily_cycle == at.date():
            return 0

        state = await self._risk.current_state(now=at)
        if state.lock_state.blocks_new_trades:
            # Journee verrouillee : analyser ne servirait qu'a bruler des
            # jetons pour un refus certain (PLAN section 154).
            _logger.info("cycle journalier saute", lock_state=state.lock_state.value)
            self._last_daily_cycle = at.date()
            return 0

        self._last_daily_cycle = at.date()
        triggered = 0
        for pair in self._config.pairs:
            if await self._trigger(pair, trigger="DAILY_CYCLE", now=at):
                triggered += 1
        _logger.info("cycle journalier declenche", pairs=len(self._config.pairs))
        return triggered


def next_daily_cycle(after: datetime, *, hour_utc: int) -> datetime:
    """Prochain declenchement du cycle journalier, en UTC."""
    moment = after.astimezone(UTC)
    candidate = datetime.combine(moment.date(), time(hour=hour_utc), tzinfo=UTC)
    if candidate <= moment:
        candidate += timedelta(days=1)
    return candidate


def pairs_from(raw: Sequence[str]) -> tuple[Pair, ...]:
    return tuple(Pair(value) for value in raw)


__all__ = [
    "CycleTrigger",
    "Scheduler",
    "SchedulerConfig",
    "TickReport",
    "next_daily_cycle",
    "pairs_from",
]
