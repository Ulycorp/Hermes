"""Sequence de demarrage et recuperation (PLAN section 123, FONCTIONNEMENT sections 7 et 39).

    « Avant TRADING_ENABLED : DB healthy, broker healthy, positions
      reconciled, orders reconciled, risk state reconstructed, watch
      conditions restored, clock synced. »  (PLAN section 123)

    « Si incoherence : KILL_SWITCH »  (FONCTIONNEMENT sections 7 et 39)

Ce module est la porte d'entree du systeme apres un reboot du VPS. Il ne
repare rien et ne decide rien : il **verifie**, puis autorise ou refuse le
trading. Trois issues seulement :

- toutes les verifications passent  -> `trading_enabled = True` ;
- une dependance manque a l'appel   -> `trading_enabled = False`, sans kill
  switch : on ne sait pas, donc on n'affirme rien ;
- une **incoherence** est constatee -> kill switch, conformement a la regle
  ci-dessus. Le broker fait foi ; l'ecart local/broker n'est jamais « corrige »
  automatiquement, car choisir quel cote a raison serait une decision metier.

Le cas particulier de la base de donnees : l'etat du Risk Engine — kill
switch compris — y est persiste. Base injoignable = kill switch impossible a
enregistrer. La sequence s'arrete alors immediatement avec `halted = True` et
le processus doit refuser de demarrer, plutot que de tourner en pretendant
etre verrouille.

Discipline heritee des phases precedentes : une source absente ne produit
jamais une valeur plausible (`SKIPPED`), et l'ordre des verifications suit
FONCTIONNEMENT section 7 pour que la premiere qui echoue soit aussi la plus
fondamentale.
"""

import asyncio
import time
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from domain.clock import utc_now
from domain.enums import EventStatus, HealthState, RiskLockState, SetupState
from domain.models import UtcDatetime
from engines.calendar import TradingCalendarService
from engines.risk import check_flat_compliance
from gateways.execution import ReconciliationService
from infrastructure.events import EventRepository
from infrastructure.execution import ExecutionRepository
from infrastructure.hermes import SetupRepository, WatchConditionRepository
from infrastructure.logging import get_logger
from infrastructure.risk import RiskService

_logger = get_logger("bootstrap")


class StartupCheck(StrEnum):
    """Les verifications de PLAN section 123 et FONCTIONNEMENT section 7.

    Vocabulaire local au demarrage : il ne provient d'aucun document metier
    et n'a donc pas sa place dans `domain/enums`.
    """

    DATABASE = "DATABASE"
    CLOCK = "CLOCK"
    BROKER = "BROKER"
    POSITIONS = "POSITIONS"
    ORDERS = "ORDERS"
    RISK_STATE = "RISK_STATE"
    FLAT = "FLAT"
    WATCH_CONDITIONS = "WATCH_CONDITIONS"
    SETUPS = "SETUPS"
    PENDING_EVENTS = "PENDING_EVENTS"


class CheckOutcome(StrEnum):
    """Issue d'une verification.

    `INCOHERENT` et `UNAVAILABLE` bloquent tous deux le trading, mais ne
    disent pas la meme chose : la premiere constate une contradiction
    averee (kill switch), la seconde une ignorance (attente).
    """

    OK = "OK"
    INCOHERENT = "INCOHERENT"
    UNAVAILABLE = "UNAVAILABLE"
    SKIPPED = "SKIPPED"


class ClockReading(BaseModel):
    """Heure lue sur une horloge de reference, avec sa provenance."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: str
    at: UtcDatetime


class ReferenceClock(Protocol):
    """Seconde horloge, independante du processus (PLAN section 126).

    Le systeme date tout en UTC et refuse les datetimes naifs, mais rien ne
    protege d'une horloge locale fausse : un `confirmed_at` decale invalide
    silencieusement la barriere anti-look-ahead. On compare donc l'heure du
    processus a une source externe.

    Limite a garder en tete : si PostgreSQL tourne sur le meme hote, les deux
    horloges sont la meme et la comparaison ne prouve rien. La garantie NTP
    reelle est au niveau systeme (`deploy/systemd/`, `docs/runbooks/vps.md`) ;
    cette verification detecte la derive entre machines, pas l'absence de NTP
    sur une machine unique.
    """

    async def read(self) -> ClockReading: ...


class DatabaseProbe(Protocol):
    """Sonde de base de donnees (celle de `apps/common/health.py`)."""

    async def __call__(self) -> HealthState: ...


class BootstrapConfig(BaseModel):
    """Reglages de la sequence. Aucun ne provient d'un document metier."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: Derive maximale toleree entre l'horloge locale et la reference.
    max_clock_drift_seconds: float = Field(default=2.0, gt=0)
    #: Duree maximale d'une verification prise isolement.
    check_timeout_seconds: float = Field(default=30.0, gt=0)
    #: Un evenement en `DEAD_LETTER` au demarrage est-il critique ?
    #: FONCTIONNEMENT section 7 impose de « verifier les evenements non
    #: traites » sans preciser la sanction. Choix par defaut : oui — un
    #: evenement abandonne peut etre un `ORDER_FILLED` jamais comptabilise,
    #: donc une exposition inconnue. Configurable parce que le document est
    #: muet, pas parce que la prudence serait optionnelle.
    dead_letters_are_critical: bool = True


class CheckReport(BaseModel):
    """Resultat d'une verification unitaire."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    check: StartupCheck
    outcome: CheckOutcome
    detail: str
    observed: dict[str, str] = Field(default_factory=dict)

    @property
    def blocks_trading(self) -> bool:
        return self.outcome is not CheckOutcome.OK


class StartupReport(BaseModel):
    """Bilan complet du demarrage, journalise et expose par `/status`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    started_at: UtcDatetime
    completed_at: UtcDatetime
    checks: tuple[CheckReport, ...] = ()
    trading_enabled: bool = False
    kill_switch_engaged: bool = False
    #: Base injoignable : rien n'est verifiable ni persistable, le processus
    #: doit s'arreter au lieu de tourner a vide.
    halted: bool = False

    @property
    def failures(self) -> tuple[CheckReport, ...]:
        return tuple(check for check in self.checks if check.blocks_trading)

    @property
    def incoherences(self) -> tuple[CheckReport, ...]:
        return tuple(check for check in self.checks if check.outcome is CheckOutcome.INCOHERENT)


class BootSequence:
    """Verifie le systeme avant d'autoriser le trading.

    Toutes les dependances sont optionnelles a la construction : une
    dependance absente donne `SKIPPED`, ce qui bloque le trading sans
    declarer d'incoherence. Un environnement de developpement incomplet ne
    doit jamais pouvoir produire un `trading_enabled = True` mensonger.
    """

    def __init__(
        self,
        risk: RiskService,
        *,
        config: BootstrapConfig | None = None,
        database: DatabaseProbe | None = None,
        clock: ReferenceClock | None = None,
        reconciliation: ReconciliationService | None = None,
        executions: ExecutionRepository | None = None,
        watch_conditions: WatchConditionRepository | None = None,
        setups: SetupRepository | None = None,
        events: EventRepository | None = None,
        calendar: TradingCalendarService | None = None,
    ) -> None:
        self._risk = risk
        self._config = config or BootstrapConfig()
        self._database = database
        self._clock = clock
        self._reconciliation = reconciliation
        self._executions = executions
        self._watch_conditions = watch_conditions
        self._setups = setups
        self._events = events
        self._calendar = calendar

    async def run(self, *, now: datetime | None = None) -> StartupReport:
        """Execute la sequence complete et rend son bilan."""
        started = now or utc_now()
        began = time.perf_counter()
        _logger.info("sequence de demarrage")

        database = await self._guarded(self._check_database, StartupCheck.DATABASE)
        if database.outcome is not CheckOutcome.OK:
            # Sans base, ni verification ni kill switch ne sont possibles.
            _logger.critical("demarrage interrompu", check=database.check.value)
            return StartupReport(
                started_at=started,
                completed_at=_completed(started, began),
                checks=(database,),
                trading_enabled=False,
                kill_switch_engaged=False,
                halted=True,
            )

        async def clock() -> CheckReport:
            return await self._check_clock(started)

        async def risk_state() -> CheckReport:
            return await self._check_risk_state(started)

        async def setups() -> CheckReport:
            return await self._check_setups(started)

        async def flat() -> CheckReport:
            return await self._check_flat(started)

        checks: list[CheckReport] = [database]
        checks.append(await self._guarded(clock, StartupCheck.CLOCK))
        checks.extend(await self._check_broker_state(started))
        checks.append(await self._guarded(risk_state, StartupCheck.RISK_STATE))
        checks.append(await self._guarded(flat, StartupCheck.FLAT))
        checks.append(
            await self._guarded(self._check_watch_conditions, StartupCheck.WATCH_CONDITIONS)
        )
        checks.append(await self._guarded(setups, StartupCheck.SETUPS))
        checks.append(await self._guarded(self._check_events, StartupCheck.PENDING_EVENTS))

        return await self._conclude(tuple(checks), started=started, began=began)

    # ------------------------------------------------------------ conclusion

    async def _conclude(
        self, checks: tuple[CheckReport, ...], *, started: datetime, began: float
    ) -> StartupReport:
        incoherences = tuple(c for c in checks if c.outcome is CheckOutcome.INCOHERENT)
        if incoherences:
            reasons = ", ".join(f"{c.check.value}:{c.detail}" for c in incoherences)
            await self._risk.set_kill_switch(
                engaged=True, reason=f"STARTUP_INCOHERENCE : {reasons}", now=started
            )
            _logger.critical(
                "incoherence au demarrage : kill switch",
                checks=[c.check.value for c in incoherences],
            )

        state = await self._risk.current_state(now=started)
        blocking = tuple(c for c in checks if c.blocks_trading)
        enabled = not blocking and not state.kill_switch_engaged
        if enabled:
            _logger.info("systeme verifie : TRADING_ENABLED")
        else:
            _logger.warning(
                "trading non autorise au demarrage",
                blocking=[c.check.value for c in blocking],
                kill_switch=state.kill_switch_engaged,
            )

        return StartupReport(
            started_at=started,
            completed_at=_completed(started, began),
            checks=checks,
            trading_enabled=enabled,
            kill_switch_engaged=state.kill_switch_engaged,
        )

    # ------------------------------------------------------------ enveloppe

    async def _guarded(self, check: "_CheckCallable", name: StartupCheck) -> CheckReport:
        """Borne une verification dans le temps et neutralise ses exceptions.

        Une sonde qui leve ne doit pas empecher les suivantes de s'executer :
        l'operateur a besoin du bilan complet, pas de la premiere erreur. Une
        panne de sonde devient `UNAVAILABLE`, jamais `INCOHERENT` — on ignore,
        on ne constate pas.
        """
        try:
            async with asyncio.timeout(self._config.check_timeout_seconds):
                return await check()
        except TimeoutError:
            return _unavailable(name, f"timeout apres {self._config.check_timeout_seconds}s")
        except Exception as exc:  # noqa: BLE001 - un demarrage ne propage pas
            _logger.error("verification en echec", check=name.value, error_type=type(exc).__name__)
            return _unavailable(name, type(exc).__name__)

    # ---------------------------------------------------------- verifications

    async def _check_database(self) -> CheckReport:
        if self._database is None:
            return _skipped(StartupCheck.DATABASE, "aucune sonde de base configuree")
        state = await self._database()
        if state is HealthState.UP:
            return _ok(StartupCheck.DATABASE, "base joignable")
        return _unavailable(StartupCheck.DATABASE, f"base {state.value}")

    async def _check_clock(self, at: datetime) -> CheckReport:
        """Compare l'heure du processus a une source externe.

        La comparaison porte sur `at`, l'instant que le processus considere
        comme « maintenant » : c'est bien cette valeur qui datera ensuite les
        bougies, les confirmations et les peremptions. En production elle
        vaut `utc_now()` ; l'injecter rend la sonde deterministe sans changer
        ce qu'elle mesure.
        """
        if self._clock is None:
            return _skipped(StartupCheck.CLOCK, "aucune horloge de reference configuree")
        reading = await self._clock.read()
        drift = abs(at - reading.at)
        observed = {"source": reading.source, "drift_seconds": f"{drift.total_seconds():.3f}"}
        if drift > timedelta(seconds=self._config.max_clock_drift_seconds):
            # Une horloge fausse fausse tout ce qui est date : `confirmed_at`,
            # fenetres de session, peremption des setups et des approbations.
            return CheckReport(
                check=StartupCheck.CLOCK,
                outcome=CheckOutcome.INCOHERENT,
                detail=(
                    f"derive de {drift.total_seconds():.3f}s vs {reading.source} "
                    f"(maximum {self._config.max_clock_drift_seconds}s)"
                ),
                observed=observed,
            )
        return _ok(StartupCheck.CLOCK, f"horloge alignee sur {reading.source}", observed)

    async def _check_broker_state(self, at: datetime) -> list[CheckReport]:
        """Broker, positions et ordres : une seule reconciliation, trois constats."""
        if self._reconciliation is None:
            return [
                _skipped(StartupCheck.BROKER, "aucune reconciliation configuree"),
                _skipped(StartupCheck.POSITIONS, "aucune reconciliation configuree"),
                _skipped(StartupCheck.ORDERS, "aucune reconciliation configuree"),
            ]

        try:
            async with asyncio.timeout(self._config.check_timeout_seconds):
                report = await self._reconciliation.reconcile(now=at)
        except TimeoutError:
            _logger.error("reconciliation de demarrage impossible", error_type="timeout")
            return [
                _unavailable(StartupCheck.BROKER, "timeout"),
                _unavailable(StartupCheck.POSITIONS, "reconciliation impossible"),
                _unavailable(StartupCheck.ORDERS, "reconciliation impossible"),
            ]
        except Exception as exc:  # noqa: BLE001 - un demarrage ne propage pas
            detail = type(exc).__name__
            _logger.error("reconciliation de demarrage impossible", error_type=detail)
            return [
                _unavailable(StartupCheck.BROKER, detail),
                _unavailable(StartupCheck.POSITIONS, "reconciliation impossible"),
                _unavailable(StartupCheck.ORDERS, "reconciliation impossible"),
            ]

        if not report.broker_reachable:
            # `ReconciliationService` a deja engage le kill switch : sans le
            # broker, l'exposition est inconnue (MASTER section 24).
            return [
                _unavailable(StartupCheck.BROKER, "broker injoignable"),
                _unavailable(StartupCheck.POSITIONS, "exposition non verifiable"),
                _unavailable(StartupCheck.ORDERS, "exposition non verifiable"),
            ]

        checks = [
            _ok(
                StartupCheck.BROKER,
                "broker joignable",
                {"open_positions": str(report.broker_open_positions)},
            )
        ]
        observed = {
            "local": str(report.local_open_positions),
            "broker": str(report.broker_open_positions),
        }
        if report.discrepancies:
            kinds = ", ".join(sorted({d.kind.value for d in report.discrepancies}))
            checks.append(
                CheckReport(
                    check=StartupCheck.POSITIONS,
                    outcome=CheckOutcome.INCOHERENT,
                    detail=f"{len(report.discrepancies)} ecart(s) : {kinds}",
                    observed=observed,
                )
            )
        else:
            checks.append(_ok(StartupCheck.POSITIONS, "positions alignees sur le broker", observed))
        checks.append(await self._guarded(self._check_orders, StartupCheck.ORDERS))
        return checks

    async def _check_orders(self) -> CheckReport:
        """Ordres a issue inconnue (EXEC-012) : jamais rejoues, toujours signales."""
        if self._executions is None:
            return _skipped(StartupCheck.ORDERS, "aucun depot d'execution configure")
        unresolved = await self._executions.list_orders_needing_reconciliation()
        if unresolved:
            return CheckReport(
                check=StartupCheck.ORDERS,
                outcome=CheckOutcome.INCOHERENT,
                detail=f"{len(unresolved)} ordre(s) a issue inconnue",
                observed={"unresolved": str(len(unresolved))},
            )
        return _ok(StartupCheck.ORDERS, "aucun ordre en suspens")

    async def _check_risk_state(self, at: datetime) -> CheckReport:
        """Etat du Risk Engine reconstruit, et coherent avec les positions.

        FONCTIONNEMENT section 7 impose de « verifier les positions
        heritees » : le compteur du Risk Engine et l'inventaire reel doivent
        concorder, sinon les plafonds de sheet section 58 sont calcules sur
        une base fausse.
        """
        state = await self._risk.current_state(now=at)
        observed = {
            "business_date": state.business_date.isoformat(),
            "lock_state": state.lock_state.value,
            "open_positions": str(state.open_positions),
        }

        if self._executions is not None:
            local = len(await self._executions.list_open_positions())
            observed["local_open_positions"] = str(local)
            if local != state.open_positions:
                return CheckReport(
                    check=StartupCheck.RISK_STATE,
                    outcome=CheckOutcome.INCOHERENT,
                    detail=(
                        f"le Risk Engine compte {state.open_positions} position(s) "
                        f"ouverte(s), le depot d'execution {local}"
                    ),
                    observed=observed,
                )

        if state.lock_state is RiskLockState.KILL_SWITCH:
            # Verrou herite, pas une nouvelle incoherence : on le constate
            # sans le reprovoquer, et la liberation reste manuelle (RISK-021).
            return _unavailable(
                StartupCheck.RISK_STATE, "kill switch actif avant le demarrage", observed
            )
        return _ok(
            StartupCheck.RISK_STATE,
            f"etat reconstruit ({state.lock_state.value})",
            observed,
        )

    async def _check_flat(self, at: datetime) -> CheckReport:
        """Le flat quotidien a-t-il ete respecte ? (ROUTINE-022, plan section 11.8)

        Le flat obligatoire a supprime la notion de position heritee : passe
        l'echeance du soir, l'inventaire doit etre vide. Une position qui a
        survecu n'est pas un cas normal a reconcilier, c'est une violation —
        d'ou `INCOHERENT`, donc kill switch.

        La verification ne se declenche qu'**apres** l'echeance du jour : un
        demarrage a 10h00 avec deux positions ouvertes est parfaitement sain,
        et le dire violation rendrait tout redemarrage de journee impossible.
        """
        if self._calendar is None:
            return _skipped(StartupCheck.FLAT, "aucun calendrier configure")
        if self._executions is None:
            return _skipped(StartupCheck.FLAT, "aucun depot d'execution configure")

        trading_date = self._calendar.trading_day_id(at)
        deadline = self._calendar.flat_deadline(trading_date)
        open_positions = await self._executions.list_open_positions()
        observed = {
            "trading_date": trading_date.isoformat(),
            "flat_deadline": deadline.isoformat(),
            "open_positions": str(len(open_positions)),
        }

        violation = check_flat_compliance(
            at=at,
            trading_date=trading_date,
            open_positions=len(open_positions),
            calendar=self._calendar.config,
        )
        if violation is None and at < deadline:
            return _ok(
                StartupCheck.FLAT,
                f"journee en cours, flat attendu a {deadline.isoformat()}",
                observed,
            )
        if violation is not None:
            return CheckReport(
                check=StartupCheck.FLAT,
                outcome=CheckOutcome.INCOHERENT,
                detail=(
                    f"{violation} : {len(open_positions)} position(s) ouverte(s) "
                    f"apres l'echeance de {deadline.isoformat()}"
                ),
                observed=observed,
            )
        return _ok(StartupCheck.FLAT, "flat respecte, aucune position ouverte", observed)

    async def _check_watch_conditions(self) -> CheckReport:
        """Les WatchConditions vivent en base : les restaurer, c'est les relire."""
        if self._watch_conditions is None:
            return _skipped(StartupCheck.WATCH_CONDITIONS, "aucun depot configure")
        active = await self._watch_conditions.list_active()
        return _ok(
            StartupCheck.WATCH_CONDITIONS,
            f"{len(active)} condition(s) de surveillance restauree(s)",
            {"active": str(len(active))},
        )

    async def _check_setups(self, at: datetime) -> CheckReport:
        """Setups actifs (FONCTIONNEMENT section 7).

        Un setup perime encore actif n'est pas une incoherence : le balayage
        du scheduler (RISK-025) le fermera. On le compte pour que l'operateur
        voie tout de suite ce que le systeme a herite.
        """
        if self._setups is None:
            return _skipped(StartupCheck.SETUPS, "aucun depot de setups configure")
        active = [
            setup
            for state in (SetupState.TECHNICAL_WAIT, SetupState.READY_FOR_REVIEW)
            for setup in await self._setups.list_by_state(state)
        ]
        expired = [s for s in active if s.expires_at is not None and s.expires_at <= at]
        return _ok(
            StartupCheck.SETUPS,
            f"{len(active)} setup(s) actif(s), dont {len(expired)} perime(s)",
            {"active": str(len(active)), "expired": str(len(expired))},
        )

    async def _check_events(self) -> CheckReport:
        """Evenements non traites (FONCTIONNEMENT section 7)."""
        if self._events is None:
            return _skipped(StartupCheck.PENDING_EVENTS, "aucun depot d'evenements configure")
        counts = await self._events.count_by_status()
        pending = counts.get(EventStatus.PENDING, 0)
        processing = counts.get(EventStatus.PROCESSING, 0)
        dead = counts.get(EventStatus.DEAD_LETTER, 0)
        observed = {
            "pending": str(pending),
            "processing": str(processing),
            "dead_letter": str(dead),
        }

        if processing:
            # Reclames par un worker mort avant la fin : ils ne seront pas
            # repris tant que personne ne les requeue (backlog P15-001). On
            # ne requeue pas ici : rejouer un evenement dont on ignore
            # l'avancement est precisement ce qu'interdit EXEC-012.
            _logger.error("evenements bloques en PROCESSING au demarrage", count=processing)

        if dead and self._config.dead_letters_are_critical:
            return CheckReport(
                check=StartupCheck.PENDING_EVENTS,
                outcome=CheckOutcome.INCOHERENT,
                detail=f"{dead} evenement(s) abandonne(s) en DEAD_LETTER",
                observed=observed,
            )
        return _ok(
            StartupCheck.PENDING_EVENTS,
            f"{pending} en attente, {processing} en cours, {dead} abandonne(s)",
            observed,
        )


class _CheckCallable(Protocol):
    async def __call__(self) -> CheckReport: ...


def _completed(started: datetime, began: float) -> datetime:
    """Fin de sequence = debut + duree mesuree.

    La duree vient de `perf_counter` et non de la difference de deux
    `utc_now()` : elle mesure alors la sequence elle-meme, sans dependre de
    l'horloge que cette sequence est justement en train de verifier.
    """
    return started + timedelta(seconds=time.perf_counter() - began)


def _ok(check: StartupCheck, detail: str, observed: dict[str, str] | None = None) -> CheckReport:
    return CheckReport(check=check, outcome=CheckOutcome.OK, detail=detail, observed=observed or {})


def _unavailable(
    check: StartupCheck, detail: str, observed: dict[str, str] | None = None
) -> CheckReport:
    return CheckReport(
        check=check, outcome=CheckOutcome.UNAVAILABLE, detail=detail, observed=observed or {}
    )


def _skipped(check: StartupCheck, detail: str) -> CheckReport:
    return CheckReport(check=check, outcome=CheckOutcome.SKIPPED, detail=detail)


def render_startup_report(report: StartupReport) -> str:
    """Rend le bilan en texte, pour les journaux et le runbook."""
    lines = [
        f"Demarrage {report.started_at.isoformat()} "
        f"({(report.completed_at - report.started_at).total_seconds():.2f}s)",
        "",
    ]
    for check in report.checks:
        lines.append(f"  [{check.outcome.value:<12}] {check.check.value:<17} {check.detail}")
    lines.append("")
    if report.halted:
        lines.append("ARRET : base de donnees injoignable, aucun etat n'est verifiable.")
    elif report.trading_enabled:
        lines.append("TRADING_ENABLED")
    else:
        blocking = ", ".join(c.check.value for c in report.failures)
        lines.append(f"TRADING_DISABLED (bloquant : {blocking or 'kill switch actif'})")
    if report.kill_switch_engaged:
        lines.append("KILL_SWITCH engage : liberation manuelle requise (RISK-021).")
    return "\n".join(lines)


__all__ = [
    "BootSequence",
    "BootstrapConfig",
    "CheckOutcome",
    "CheckReport",
    "ClockReading",
    "DatabaseProbe",
    "ReferenceClock",
    "StartupCheck",
    "StartupReport",
    "render_startup_report",
]
