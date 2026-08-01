"""Orchestrateur de la routine quotidienne (plan section 12.1).

    « Le service orchestre le temps. Hermes reste le decideur. »

Ce processus fait avancer la journee selon le calendrier et declenche les
travaux de jalon. Il ne juge aucun marche, ne choisit aucune paire et
n'ouvre aucune position : la seule chose qu'il sache, c'est quelle heure il
est et ce que cette heure impose.

Trois regles structurent le tick :

1. **un jalon manque ne se rattrape pas en le simulant.** Quand la machine a
   pris du retard — redemarrage du VPS a 15h00 — l'orchestrateur traverse
   les etats manquants pour se resynchroniser, mais n'execute **que** le
   travail du jalon courant. Rejouer a 15h00 le pre-open de 08h00
   fabriquerait une verification qui n'a jamais eu lieu ;
2. **les etats d'Hermes sont des barrieres.** `BRIEF_VALIDATED` et
   `WATCHLIST_LOCKED` sont des actes de decision (sections 7.4 et 7.6) :
   l'orchestrateur ne les franchit pas seul. Une journee bloquee sur
   `BRIEF_BUILDING` pendant que l'horloge dit `LONDON_PRIME` est exactement
   l'anomalie que la separation phase/etat existe pour rendre visible. La
   seule exception est la fin de journee : passe l'entry lock, le flat et le
   journal doivent avoir lieu meme si le brief n'a jamais ete valide ;
3. **une panne de jalon ne decide rien.** Un travail qui leve est
   journalise et rendu dans `failures` ; il ne transforme jamais la journee
   en `FAILED` de lui-meme. Declarer une journee perdue est une decision,
   et elle passe par `fail()`.

Comme le Watcher et le Scheduler, ce service est un processus Python
autonome sous systemd : l'audit de la phase 0 a etabli que le framework
n'offre aucune primitive de planification.
"""

import asyncio
from collections.abc import Awaitable
from datetime import date, datetime
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from apps.daily_routine.jobs import RoutineJobs
from apps.daily_routine.state_machine import (
    HERMES_OWNED,
    NOMINAL_PATH,
    advance,
    can_advance,
    expected_state_for,
    is_behind,
    rank,
    record_phase,
    start_routine,
)
from domain.clock import utc_now
from domain.enums import RoutineState, TradingPhase
from domain.models import DailyRoutineState, FlatOperation, TradingDay
from engines.calendar import TradingCalendarService
from infrastructure.logging import get_logger

_logger = get_logger("daily-routine.orchestrator")

#: Phases de fin de journee. Elles doivent se derouler quoi qu'il arrive :
#: le flat n'attend pas qu'un brief ait ete valide (section 14.4).
_END_OF_DAY_PHASES: frozenset[TradingPhase] = frozenset(
    {
        TradingPhase.ENTRY_CLOSED,
        TradingPhase.PRE_FLAT,
        TradingPhase.MANDATORY_FLAT,
        TradingPhase.JOURNAL,
        TradingPhase.WEEKLY_REVIEW,
        TradingPhase.CLOSED,
    }
)


class RoutineStateStore(Protocol):
    """Persistance de l'avancement de la journee.

    Sous-ensemble strict de `infrastructure.routine.RoutineStateRepository` :
    l'orchestrateur ne travaille jamais que sur la journee courante, qu'il
    designe par sa date — la seule cle qu'il possede a partir de l'horloge.
    """

    async def save(self, state: DailyRoutineState) -> None: ...

    async def get_for_date(self, trading_date: date) -> DailyRoutineState | None: ...


class FlatTrigger(Protocol):
    """Declenche la sequence de flat. `FlatManager.run` la satisfait.

    Passe par un protocole plutot que par une dependance directe : la
    routine orchestre le temps, elle n'a pas a connaitre le chemin qui mene
    au broker.
    """

    async def __call__(self, *, now: datetime, trading_day: TradingDay) -> FlatOperation: ...


class RoutineOrchestratorConfig(BaseModel):
    """Reglages de l'orchestrateur. Aucun ne vient d'un document metier."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tick_seconds: float = Field(default=60.0, gt=0)
    #: Garde-fou contre une boucle de transition : la journee la plus longue
    #: compte moins d'etats que le parcours nominal.
    max_transitions_per_tick: int = Field(default=len(NOMINAL_PATH), ge=1)


class RoutineTickReport(BaseModel):
    """Ce que le tick a constate et declenche."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    at: datetime
    trading_date: date
    phase: TradingPhase
    state_before: RoutineState | None = None
    state_after: RoutineState | None = None
    #: Etats traverses pendant ce tick, dans l'ordre.
    transitions: tuple[RoutineState, ...] = ()
    #: Etats traverses en rattrapage : leur travail de jalon n'a pas ete
    #: execute, parce que son heure est passee.
    catch_up: tuple[RoutineState, ...] = ()
    jobs_run: tuple[str, ...] = ()
    #: Barriere sur laquelle la journee attend une decision d'Hermes.
    blocked_on: RoutineState | None = None
    behind: bool = False
    failures: tuple[str, ...] = ()
    #: Motif d'un tick sans effet (jour non ouvre, journee terminee).
    skipped_reason: str | None = None


class _WalkResult(BaseModel):
    """Resultat interne d'une resynchronisation de la machine."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    transitions: tuple[RoutineState, ...] = ()
    catch_up: tuple[RoutineState, ...] = ()
    jobs_run: tuple[str, ...] = ()
    blocked_on: RoutineState | None = None


class DailyRoutineOrchestrator:
    """Fait avancer la journee au rythme du calendrier."""

    def __init__(
        self,
        calendar: TradingCalendarService,
        jobs: RoutineJobs,
        states: RoutineStateStore,
        *,
        config: RoutineOrchestratorConfig | None = None,
        flat: FlatTrigger | None = None,
    ) -> None:
        self._calendar = calendar
        self._jobs = jobs
        self._states = states
        self._config = config or RoutineOrchestratorConfig()
        self._flat = flat

    async def tick(self, *, now: datetime | None = None) -> RoutineTickReport:
        """Un pas d'horloge : resynchronise la machine et declenche les jalons."""
        at = now or utc_now()
        trading_date = self._calendar.trading_day_id(at)
        phase = self._calendar.current_phase(at)

        if not self._calendar.is_trading_day(trading_date):
            # Week-end ou ferie : aucune routine n'est ouverte. Creer une
            # journee vide donnerait des statistiques de jours ouvres faux.
            return RoutineTickReport(
                at=at,
                trading_date=trading_date,
                phase=phase,
                skipped_reason="NON_TRADING_DAY",
            )

        failures: list[str] = []
        jobs_run: list[str] = []

        state = await self._states.get_for_date(trading_date)
        if state is None:
            state, opened, blocked = await self._open_day(trading_date, phase=phase, at=at)
            if state is None:
                return RoutineTickReport(
                    at=at,
                    trading_date=trading_date,
                    phase=phase,
                    failures=tuple(blocked),
                    skipped_reason="TRADING_DAY_UNAVAILABLE",
                )
            jobs_run.extend(opened)

        before = state.state
        state = record_phase(state, phase, at=at)

        if before.is_terminal:
            await self._states.save(state)
            return RoutineTickReport(
                at=at,
                trading_date=trading_date,
                phase=phase,
                state_before=before,
                state_after=state.state,
                skipped_reason=f"TERMINAL_{before.value}",
            )

        state, walk = await self._walk(state, phase=phase, at=at, failures=failures)
        await self._states.save(state)
        jobs_run.extend(walk.jobs_run)

        report = RoutineTickReport(
            at=at,
            trading_date=trading_date,
            phase=phase,
            state_before=before,
            state_after=state.state,
            transitions=walk.transitions,
            catch_up=walk.catch_up,
            jobs_run=tuple(jobs_run),
            blocked_on=walk.blocked_on,
            behind=is_behind(state, phase),
            failures=tuple(failures),
        )
        if report.behind:
            _logger.warning(
                "routine en retard sur l'horloge",
                trading_date=trading_date.isoformat(),
                phase=phase.value,
                state=state.state.value,
                blocked_on=report.blocked_on.value if report.blocked_on else None,
            )
        return report

    async def run_forever(self, *, stop: asyncio.Event | None = None) -> None:
        _logger.info("routine quotidienne demarree", tick=self._config.tick_seconds)
        while stop is None or not stop.is_set():
            try:
                await self.tick()
            except Exception as exc:  # noqa: BLE001 - la routine ne meurt pas
                # Meme discipline que le Watcher et le Scheduler : le service
                # survit a une panne de dependance et reessaie au tick suivant.
                _logger.error("tick de routine en echec", error_type=type(exc).__name__)
            await asyncio.sleep(self._config.tick_seconds)
        _logger.info("routine quotidienne arretee")

    # ------------------------------------------------------------ barrieres

    async def confirm(
        self, to: RoutineState, *, at: datetime | None = None, reason: str | None = None
    ) -> DailyRoutineState:
        """Franchit une barriere apres une decision d'Hermes.

        Reserve a `BRIEF_VALIDATED` et `WATCHLIST_LOCKED` : ce sont les deux
        seuls etats que l'horloge ne peut pas atteindre seule. Ouvrir cette
        methode a tous les etats ferait de l'orchestrateur un mutateur
        generique, et la machine cesserait d'etre une garantie.
        """
        if to not in HERMES_OWNED:
            msg = (
                f"{to.value} n'est pas une barriere d'Hermes : "
                f"attendu l'un de {sorted(s.value for s in HERMES_OWNED)}"
            )
            raise ValueError(msg)
        moment = at or utc_now()
        state = await self._require_state(moment)
        state = advance(state, to, at=moment, reason=reason)
        await self._states.save(state)
        _logger.info(
            "barriere franchie par Hermes",
            state=to.value,
            trading_date=state.trading_date.isoformat(),
        )
        return state

    async def fail(self, *, reason: str, at: datetime | None = None) -> DailyRoutineState:
        """Declare la journee perdue. Le motif est obligatoire (section 12.2)."""
        moment = at or utc_now()
        state = await self._require_state(moment)
        state = advance(state, RoutineState.FAILED, at=moment, reason=reason)
        await self._states.save(state)
        _logger.error(
            "journee de routine en echec",
            trading_date=state.trading_date.isoformat(),
            reason=reason,
        )
        return state

    async def _require_state(self, at: datetime) -> DailyRoutineState:
        trading_date = self._calendar.trading_day_id(at)
        state = await self._states.get_for_date(trading_date)
        if state is None:
            msg = f"aucune routine ouverte pour {trading_date.isoformat()}"
            raise LookupError(msg)
        return state

    # ------------------------------------------------------------ interne

    async def _open_day(
        self, trading_date: date, *, phase: TradingPhase, at: datetime
    ) -> tuple[DailyRoutineState | None, list[str], list[str]]:
        """Ouvre la journee : reset de 23h00 puis machine en `CREATED`.

        Le reset precede la machine parce qu'il cree le `TradingDay` — donc
        le statut `NO_TRADE_DEFAULT` eventuel — et qu'une routine sans
        journee ne saurait pas si elle a le droit de trader.

        Rend `(etat, jalons executes, echecs bloquants)`.
        """
        try:
            reset = await self._jobs.reset_checks(now=at)
        except Exception as exc:  # noqa: BLE001 - un jalon ne propage pas
            _logger.error("reset de journee impossible", error_type=type(exc).__name__)
            return (None, [], [f"reset_checks:{type(exc).__name__}"])

        if reset.trading_day_id is None:  # pragma: no cover - garde-fou
            return (None, [], ["reset_checks:TRADING_DAY_MISSING"])

        state = start_routine(
            trading_day_id=reset.trading_day_id,
            trading_date=trading_date,
            at=at,
            phase=phase,
        )
        await self._states.save(state)
        _logger.info(
            "journee de routine ouverte",
            trading_date=trading_date.isoformat(),
            status=reset.status.value,
        )
        return (state, ["reset_checks"], [])

    async def _walk(
        self,
        state: DailyRoutineState,
        *,
        phase: TradingPhase,
        at: datetime,
        failures: list[str],
    ) -> tuple[DailyRoutineState, "_WalkResult"]:
        """Avance jusqu'a l'etat que l'horloge impose, un pas a la fois."""
        target = expected_state_for(phase)
        transitions: list[RoutineState] = []
        catch_up: list[RoutineState] = []
        jobs_run: list[str] = []
        blocked_on: RoutineState | None = None

        for _ in range(self._config.max_transitions_per_tick):
            if rank(state.state) >= rank(target):
                break
            following = self._next_state(state.state, target)
            if following is None:
                break
            if following in HERMES_OWNED and phase not in _END_OF_DAY_PHASES:
                blocked_on = following
                break

            state = advance(state, following, at=at)
            transitions.append(following)
            if following is not target:
                # Rattrapage : l'heure de ce jalon est passee, son travail ne
                # se rejoue pas apres coup.
                catch_up.append(following)
                continue
            jobs_run.extend(await self._run_jobs(following, at=at, failures=failures))

        # Le tick peut arriver alors que la machine est deja sur la cible :
        # les jalons recurrents (sentinelle) doivent tourner quand meme.
        if not transitions and state.state is target:
            jobs_run.extend(await self._run_recurring(target, at=at, failures=failures))

        return (
            state,
            _WalkResult(
                transitions=tuple(transitions),
                catch_up=tuple(catch_up),
                jobs_run=tuple(jobs_run),
                blocked_on=blocked_on,
            ),
        )

    def _next_state(self, current: RoutineState, target: RoutineState) -> RoutineState | None:
        """Prochain etat vers la cible, en respectant la table de transitions.

        Quand plusieurs destinations sont permises — vendredi, ou l'entry
        lock coupe l'overlap — la plus proche de la cible est retenue. Le
        choix reste borne par la table : aucun raccourci n'est fabrique ici.
        """
        allowed = [
            candidate
            for candidate in NOMINAL_PATH
            if can_advance(current, candidate)
            and candidate is not current
            and rank(candidate) <= rank(target)
        ]
        if not allowed:
            return None
        return max(allowed, key=rank)

    async def _run_jobs(
        self, state: RoutineState, *, at: datetime, failures: list[str]
    ) -> list[str]:
        """Travaux attaches a l'entree dans un etat."""
        jobs = self._jobs
        match state:
            case RoutineState.ASIA_SENTINEL:
                return await self._guarded("asia_sentinel", jobs.asia_sentinel(now=at), failures)
            case RoutineState.LONDON_PREOPEN:
                return await self._guarded("london_preopen", jobs.london_preopen(now=at), failures)
            case RoutineState.ENTRY_CLOSED:
                # 21h30 porte deux jalons : le verrou d'entree et la revue
                # des time stops (sections 12.13 et 14.2).
                done = await self._guarded("entry_lock", jobs.entry_lock(now=at), failures)
                done += await self._guarded(
                    "time_stop_review", jobs.time_stop_review(now=at), failures
                )
                return done
            case RoutineState.FLATTENING:
                return await self._run_flat(at=at, failures=failures)
            case RoutineState.JOURNALING:
                return await self._guarded("journal", jobs.journal(now=at), failures)
            case RoutineState.WEEKLY_REVIEW:
                return await self._guarded("weekly_review", jobs.weekly_review(now=at), failures)
            case _:
                return []

    async def _run_recurring(
        self, state: RoutineState, *, at: datetime, failures: list[str]
    ) -> list[str]:
        """Jalons qui se rejouent a chaque tick tant que la phase dure.

        Seule la sentinelle asiatique est dans ce cas : elle surveille six
        heures durant, pas un instant (section 12.4).
        """
        if state is not RoutineState.ASIA_SENTINEL:
            return []
        return await self._guarded("asia_sentinel", self._jobs.asia_sentinel(now=at), failures)

    async def _run_flat(self, *, at: datetime, failures: list[str]) -> list[str]:
        """Declenche la sequence de flat, si un declencheur est branche."""
        if self._flat is None:
            failures.append("flat:NO_TRIGGER_CONFIGURED")
            _logger.error("entree en FLATTENING sans declencheur de flat")
            return []
        trading_date = self._calendar.trading_day_id(at)
        day = await self._jobs.trading_day(trading_date)
        if day is None:
            failures.append("flat:TRADING_DAY_MISSING")
            return []
        try:
            operation = await self._flat(now=at, trading_day=day)
        except Exception as exc:  # noqa: BLE001 - un jalon ne propage pas
            failures.append(f"flat:{type(exc).__name__}")
            _logger.error("sequence de flat en echec", error_type=type(exc).__name__)
            return []
        if not operation.is_clean:
            failures.append(f"flat:{operation.outcome}")
        return ["flat"]

    async def _guarded(self, name: str, work: Awaitable[object], failures: list[str]) -> list[str]:
        """Execute un travail de jalon sans laisser son echec tuer le tick."""
        try:
            await work
        except Exception as exc:  # noqa: BLE001 - un jalon ne propage pas
            failures.append(f"{name}:{type(exc).__name__}")
            _logger.error("jalon en echec", job=name, error_type=type(exc).__name__)
            return []
        return [name]


__all__ = [
    "DailyRoutineOrchestrator",
    "FlatTrigger",
    "RoutineOrchestratorConfig",
    "RoutineStateStore",
    "RoutineTickReport",
]
