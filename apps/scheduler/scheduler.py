"""Scheduler (MASTER section 15, FONCTIONNEMENT section 8, plan section 13.4).

L'audit de la phase 0 a etabli que le framework n'offre **aucune primitive de
planification** (`cron / scheduler` : `NOT_SUPPORTED`). Ce service est donc un
processus Python autonome, redemarre par systemd — ce qui est aussi ce
qu'exigent les invariants : le reveil d'Hermes ne peut pas dependre d'une
session Hermes vivante (invariant 6), et le kill switch ne peut pas dependre
du framework (invariant 11).

    « Le Scheduler demande au Calendar Service le prochain timestamp UTC.
      Ne pas creer un cron UTC fixe correspondant a 07h00 Paris. »
      (plan section 13.4)

C'est la regle qui structure ce module. Aucune heure n'est ecrite ici : les
jalons viennent de `TradingCalendarService`, donc ils respirent avec l'heure
d'ete et avec le regime du vendredi. Un cron a 05:00 UTC serait juste six mois
par an et faux les six autres, sans que rien ne le signale.

Cinq taches, toutes **deterministes** :

1. **jalons de la routine** (section 13.1) : emettre l'evenement temporel de
   chaque jalon franchi de la journee logique ;
2. **reset journalier** (sheet section 4) : relire l'etat du Risk Engine sur
   la journee **logique** du calendrier, jamais sur la date UTC ;
3. **reconciliation** (PLAN section 65) : comparer local et broker ;
4. **peremption des setups** (RISK-025) : emettre `SETUP_EXPIRED` ;
5. **cycle journalier** : declencher l'analyse des paires suivies au jalon
   du Morning Brief — une fois par journee logique, et une seule.

Le scheduler **n'appelle jamais le broker en ecriture** et ne decide rien : il
declenche des composants qui, eux, portent leurs propres controles.

**L'idempotence vient de l'outbox, pas de la memoire.** A chaque tick, tous
les jalons deja franchis de la journee sont proposes a la publication ; la cle
de deduplication `<EVENT>:<pair|GLOBAL>:<trading_date>` (section 13.3) rend
les repetitions gratuites. C'est ce qui satisfait le critere de la section
13.6 — « routine et evenements reprennent correctement apres reboot » — sans
etat persistant cote scheduler : un jalon manque en silence couterait bien
plus cher qu'une insertion refusee.
"""

import asyncio
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from domain.clock import utc_now
from domain.enums import EventSeverity, EventType, SetupState, TradingPhase
from domain.models import EventEnvelope, Pair
from engines.calendar import ScheduledEvent, TradingCalendarService
from gateways.execution import ReconciliationService
from infrastructure.events import EventRepository
from infrastructure.hermes import SetupRepository
from infrastructure.logging import get_logger
from infrastructure.risk import RiskService

_logger = get_logger("scheduler")

#: Segment de cle utilise quand un evenement ne concerne aucune paire.
GLOBAL_SCOPE = "GLOBAL"

#: Evenements temporels emis a l'entree de chaque phase (plan section 13.1).
#: Trois phases n'y figurent pas — `NY_AFTERNOON`, `FOMC_OBSERVATION` et
#: `PRE_FLAT` (plus `CLOSED`, qui n'est pas un jalon) — parce que le catalogue
#: de la section 13.1 ne leur donne pas d'evenement. Le catalogue est ferme :
#: on n'en invente pas pour combler un trou de symetrie.
#:
#: Le vendredi porte deux evenements au meme instant : la journee se clot
#: comme les autres (section 12.15) **et** la semaine se revoit (section
#: 12.16). Supprimer le journal du vendredi ferait disparaitre un cinquieme
#: des NO_TRADE journalises.
PHASE_MILESTONES: dict[TradingPhase, tuple[EventType, ...]] = {
    TradingPhase.RESET: (EventType.TRADING_DAY_RESET,),
    TradingPhase.ASIA_SENTINEL: (EventType.ASIA_SENTINEL_STARTED,),
    TradingPhase.MORNING_BRIEF: (EventType.MORNING_BRIEF_DUE,),
    TradingPhase.LONDON_PREOPEN: (EventType.LONDON_PREOPEN_STARTED,),
    TradingPhase.LONDON_PRIME: (EventType.LONDON_PRIME_STARTED,),
    TradingPhase.MIDDAY: (EventType.MIDDAY_STARTED,),
    TradingPhase.US_NEWS_BLACKOUT: (EventType.US_BLACKOUT_STARTED,),
    TradingPhase.LONDON_NY_OVERLAP: (EventType.OVERLAP_STARTED,),
    TradingPhase.ENTRY_CLOSED: (EventType.ENTRY_LOCK_REACHED,),
    TradingPhase.MANDATORY_FLAT: (EventType.MANDATORY_FLAT_DUE,),
    TradingPhase.JOURNAL: (EventType.DAILY_JOURNAL_DUE,),
    TradingPhase.WEEKLY_REVIEW: (EventType.DAILY_JOURNAL_DUE, EventType.WEEKLY_REVIEW_DUE),
}

#: Jalons porteurs d'une contrainte : ils se voient dans un journal filtre.
WARNING_MILESTONES: frozenset[EventType] = frozenset(
    {
        EventType.US_BLACKOUT_STARTED,
        EventType.ENTRY_LOCK_REACHED,
        EventType.MANDATORY_FLAT_DUE,
    }
)


def milestone_deduplication_key(
    event_type: EventType, trading_date: date, *, pair: Pair | None = None, entity_id: str = ""
) -> str:
    """Cle de deduplication d'un jalon (plan section 13.3).

        `ASIA_RANGE_FINALIZED:EUR_USD:2026-08-03`

    La date est celle de la **journee logique**, pas la date UTC : un jalon
    franchi a 23h30 Paris appartient au lendemain, et l'ancrer sur la date UTC
    le ferait republier apres minuit.

    `entity_id` distingue les faits multiples d'une meme journee — plusieurs
    publications macro, plusieurs positions arrivees a echeance.
    """
    scope = str(pair) if pair is not None else GLOBAL_SCOPE
    parts = [event_type.value, scope, trading_date.isoformat()]
    if entity_id:
        parts.append(entity_id)
    return ":".join(parts)


class SchedulerConfig(BaseModel):
    """Reglages du scheduler. Aucun ne vient d'un document metier."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tick_seconds: float = Field(default=60.0, gt=0)
    #: Periode de reconciliation broker (P5-001).
    reconcile_every_minutes: int = Field(default=15, ge=1)
    #: Periode de balayage des setups perimes.
    expiry_sweep_minutes: int = Field(default=5, ge=1)
    #: Paires suivies : elles portent les jalons par paire et le cycle
    #: d'analyse du matin.
    pairs: tuple[Pair, ...] = ()


class TickReport(BaseModel):
    """Ce qui a ete declenche pendant un tick."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    at: datetime
    trading_date: date
    daily_reset: bool = False
    reconciled: bool = False
    discrepancies: int = 0
    setups_expired: int = 0
    cycles_triggered: int = 0
    milestones_emitted: int = 0
    macro_released: int = 0
    next_boundary_phase: TradingPhase | None = None
    next_boundary_at: datetime | None = None


class CycleTrigger(Protocol):
    """Declenche un cycle d'analyse (le scheduler ne connait pas Hermes).

    **A ne brancher que si l'event worker ne consomme pas l'outbox.**
    `MORNING_BRIEF_DUE` est route en `WAKE_HERMES` : brancher les deux
    chemins reveillerait Hermes deux fois sur le meme jalon, et reveiller
    Hermes coute cher. En production `trigger=None`, et c'est la politique
    de routage qui reveille — le worker reste le seul a le faire.
    """

    async def __call__(self, pair: Pair, *, trigger: str, now: datetime) -> bool: ...


class MacroCalendar(Protocol):
    """Publications macro datees de la journee logique (section 5.3)."""

    async def scheduled_events(self, *, trading_date: date) -> Sequence[ScheduledEvent]: ...


class Scheduler:
    """Taches periodiques du systeme, pilotees par le calendrier."""

    def __init__(
        self,
        risk: RiskService,
        events: EventRepository,
        *,
        config: SchedulerConfig | None = None,
        calendar: TradingCalendarService | None = None,
        reconciliation: ReconciliationService | None = None,
        setups: SetupRepository | None = None,
        trigger: CycleTrigger | None = None,
        macro: MacroCalendar | None = None,
    ) -> None:
        self._risk = risk
        self._events = events
        self._config = config or SchedulerConfig()
        self._calendar = calendar or TradingCalendarService()
        self._reconciliation = reconciliation
        self._setups = setups
        self._trigger = trigger
        self._macro = macro
        self._last_reconcile: datetime | None = None
        self._last_sweep: datetime | None = None

    async def tick(self, *, now: datetime | None = None) -> TickReport:
        at = now or utc_now()
        trading_date = self._calendar.trading_day_id(at)

        milestones = await self._emit_milestones(at, trading_date)
        macro = await self._emit_macro_releases(at, trading_date)
        reset = await self._daily_reset(at, trading_date)
        reconciled, discrepancies = await self._reconcile(at)
        expired = await self._sweep_expired_setups(at)
        # Le cycle d'analyse suit la publication du jalon : c'est l'outbox qui
        # garantit « une fois par journee », pas un compteur en memoire.
        cycles = await self._daily_cycle(at, opened=EventType.MORNING_BRIEF_DUE in milestones)

        boundary = self._calendar.next_boundary(at)
        return TickReport(
            at=at,
            trading_date=trading_date,
            daily_reset=reset,
            reconciled=reconciled,
            discrepancies=discrepancies,
            setups_expired=expired,
            cycles_triggered=cycles,
            milestones_emitted=len(milestones),
            macro_released=macro,
            next_boundary_phase=boundary[0] if boundary is not None else None,
            next_boundary_at=boundary[1] if boundary is not None else None,
        )

    async def run_forever(self, *, stop: asyncio.Event | None = None) -> None:
        _logger.info("scheduler demarre", tick=self._config.tick_seconds)
        while stop is None or not stop.is_set():
            delay = self._config.tick_seconds
            try:
                report = await self.tick()
                delay = self._delay_until(report)
            except Exception as exc:  # noqa: BLE001 - le scheduler ne meurt pas
                # Meme discipline que le Watcher : le scheduler survit a une
                # panne de dependance et reessaie au tick suivant.
                _logger.error("tick de scheduler en echec", error_type=type(exc).__name__)
            await asyncio.sleep(delay)
        _logger.info("scheduler arrete")

    def _delay_until(self, report: TickReport) -> float:
        """Attente jusqu'au prochain tick, bornee par le prochain jalon.

        Dormir au-dela d'un jalon le publierait en retard : un flat annonce
        avec une minute de decalage est un flat rate. La periode reste la
        borne haute — reconciliation et peremption ne suivent pas le
        calendrier de la routine.
        """
        if report.next_boundary_at is None:
            return self._config.tick_seconds
        remaining = (report.next_boundary_at - report.at).total_seconds()
        return max(0.0, min(self._config.tick_seconds, remaining))

    # ------------------------------------------------------------------ taches

    async def _emit_milestones(self, at: datetime, trading_date: date) -> set[EventType]:
        """Publie les jalons franchis de la journee logique (section 13.1).

        Tous les jalons **deja passes** sont proposes, pas seulement celui du
        tick : apres un redemarrage, la journee se rattrape d'elle-meme
        (critere de la section 13.6). Les doublons sont refuses par la cle de
        deduplication, donc la republication ne coute qu'un refus.

        Le jeu rendu contient les jalons **reellement publies**, c'est-a-dire
        franchis pour la premiere fois.

        Un jour non ouvre n'a pas de routine : ni brief, ni verrou, ni flat.
        Emettre `MORNING_BRIEF_DUE` un samedi reveillerait Hermes pour une
        seance qui n'existe pas.
        """
        published: set[EventType] = set()
        if not self._calendar.is_trading_day(trading_date):
            return published
        for phase, moment in self._calendar.phase_boundaries(trading_date):
            if moment > at:
                continue
            for event_type in PHASE_MILESTONES.get(phase, ()):
                if await self._publish_milestone(event_type, moment, trading_date):
                    published.add(event_type)

        finalized_at = self._calendar.asia_range_bounds(trading_date)[1]
        if finalized_at <= at:
            for pair in self._config.pairs:
                if await self._publish_milestone(
                    EventType.ASIA_RANGE_FINALIZED, finalized_at, trading_date, pair=pair
                ):
                    published.add(EventType.ASIA_RANGE_FINALIZED)
        return published

    async def _publish_milestone(
        self,
        event_type: EventType,
        moment: datetime,
        trading_date: date,
        *,
        pair: Pair | None = None,
        entity_id: str = "",
        payload: dict[str, str] | None = None,
    ) -> bool:
        warns = event_type in WARNING_MILESTONES
        envelope = EventEnvelope(
            type=event_type,
            severity=EventSeverity.WARNING if warns else EventSeverity.INFO,
            entity_id=entity_id or None,
            pair=pair,
            occurred_at=moment,
            deduplication_key=milestone_deduplication_key(
                event_type, trading_date, pair=pair, entity_id=entity_id
            ),
            source="scheduler",
            payload={
                "trading_date": trading_date.isoformat(),
                "milestone_at": moment.isoformat(),
                **(payload or {}),
            },
        )
        published = await self._events.publish(envelope)
        if published:
            _logger.info(
                "jalon de routine franchi",
                event_type=event_type.value,
                trading_date=trading_date.isoformat(),
                pair=str(pair) if pair is not None else GLOBAL_SCOPE,
            )
        return published

    async def _emit_macro_releases(self, at: datetime, trading_date: date) -> int:
        """Publie `MACRO_RELEASED` pour les publications deja tombees.

        Sans source de calendrier macro (P6-005), rien n'est emis : aucune
        publication n'est supposee, aucune heure « typique » n'est utilisee.
        L'evenement est route en controle deterministe — « Hermes ne trade
        jamais le spike » (section 10.1).
        """
        if self._macro is None:
            return 0
        emitted = 0
        for event in await self._macro.scheduled_events(trading_date=trading_date):
            if event.scheduled_at_utc > at:
                continue
            published = await self._publish_milestone(
                EventType.MACRO_RELEASED,
                event.scheduled_at_utc,
                trading_date,
                entity_id=event.event_id,
                payload={
                    "currency": event.currency.upper(),
                    "category": event.category.upper(),
                    "tier": event.tier,
                },
            )
            emitted += int(published)
        return emitted

    async def _daily_reset(self, at: datetime, trading_date: date) -> bool:
        """Provoque la relecture de l'etat journalier.

        Le reset est paresseux et atomique cote Risk Engine (RISK-028) : le
        scheduler ne recalcule rien, il declenche seulement la bascule pour
        qu'elle n'attende pas la premiere evaluation.

        La comparaison porte sur la **journee logique** du calendrier et non
        sur la date UTC : entre 22h00 et 00h00 UTC les deux different, et
        c'est exactement le moment du reset.
        """
        state = await self._risk.current_state(now=at)
        return state.business_date == trading_date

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

    async def _daily_cycle(self, at: datetime, *, opened: bool) -> int:
        """Declenche l'analyse des paires suivies au jalon du Morning Brief.

        `opened` vaut `True` uniquement au tick qui a **publie**
        `MORNING_BRIEF_DUE`, donc une fois par journee logique meme si le
        processus redemarre entre-temps : la garantie vient de la cle de
        deduplication, pas d'un compteur qu'un redemarrage remettrait a zero.

        Ce chemin est **exclusif** de celui de l'event worker (voir
        `CycleTrigger`) : sans declencheur branche, le reveil passe par la
        politique de routage, ce qui est le montage nominal.
        """
        if not opened or self._trigger is None:
            return 0

        state = await self._risk.current_state(now=at)
        if state.lock_state.blocks_new_trades:
            # Journee verrouillee : analyser ne servirait qu'a bruler des
            # jetons pour un refus certain (PLAN section 154).
            _logger.info("cycle journalier saute", lock_state=state.lock_state.value)
            return 0

        triggered = 0
        for pair in self._config.pairs:
            if await self._trigger(pair, trigger=EventType.MORNING_BRIEF_DUE.value, now=at):
                triggered += 1
        _logger.info("cycle journalier declenche", pairs=len(self._config.pairs))
        return triggered


def pairs_from(raw: Sequence[str]) -> tuple[Pair, ...]:
    return tuple(Pair(value) for value in raw)


__all__ = [
    "GLOBAL_SCOPE",
    "PHASE_MILESTONES",
    "WARNING_MILESTONES",
    "CycleTrigger",
    "MacroCalendar",
    "Scheduler",
    "SchedulerConfig",
    "TickReport",
    "milestone_deduplication_key",
    "pairs_from",
]
