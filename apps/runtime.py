"""Racine de composition des services de fond (PLAN sections 120-123).

Le Watcher, le Scheduler et l'Event Worker ne sont pas des services HTTP :
l'audit de la phase 0 a etabli que le framework n'offre **aucune primitive de
planification** (`cron / scheduler : NOT_SUPPORTED`), donc ce sont des
processus Python autonomes, relances par Docker ou systemd. Ce module est
leur point d'assemblage — le seul endroit ou une configuration devient des
composants concrets.

Deux principes portent tout le fichier :

**Une transaction par tour.** Chaque iteration ouvre une session, construit
les depots dessus, execute `run_once`, puis valide ou annule. Un tour rate ne
laisse jamais un demi-etat en base, et une session empoisonnee ne survit pas
a son tour. C'est aussi pourquoi les composants sont reconstruits a chaque
iteration : ils sont assez legers pour cela, et cela evite qu'un depot garde
une session morte apres une coupure PostgreSQL.

**Une dependance absente reste absente.** Le connecteur du broker de demo
n'existe pas encore : il demande un compte Capital.com reel (broker-audit
section 8). Aucun `MockBroker` n'est branche ici — un mock en production
fabriquerait des positions plausibles, ce qui est exactement le mensonge que
le systeme entier est concu pour empecher. Le broker vaut donc `None`, la
reconciliation est desactivee, et la sequence de demarrage refuse
`TRADING_ENABLED` en le disant.
"""

import asyncio
import signal
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from apps.bootstrap import BootSequence, PostgresReferenceClock, render_startup_report
from apps.bootstrap.sequence import StartupReport
from apps.daily_routine import (
    DailyRoutineOrchestrator,
    RoutineJobs,
    RoutineJobsConfig,
    RoutineOrchestratorConfig,
)
from apps.event_worker import EventWorker, WorkerConfig
from apps.scheduler import Scheduler, SchedulerConfig
from apps.watcher import CandleSnapshotSource, Watcher, WatcherConfig
from domain.enums import HealthState
from domain.models import Money
from engines.calendar import TradingCalendarService
from engines.risk import DEFAULT_CONFIG
from infrastructure.config import Settings, evaluate_trading_safety, get_settings
from infrastructure.db import (
    DEPENDENCY_NAME,
    check_database,
    create_engine,
    create_session_factory,
    session_scope,
)
from infrastructure.events import PostgresEventRepository
from infrastructure.hermes import PostgresSetupRepository, PostgresWatchConditionRepository
from infrastructure.logging import configure_logging, get_logger
from infrastructure.market_data import PostgresCandleRepository
from infrastructure.risk import (
    PersistedSessionContext,
    PostgresRiskEvaluationRepository,
    PostgresRiskStateRepository,
    RiskService,
)
from infrastructure.routine import (
    PostgresConditionalPlanRepository,
    PostgresMorningBriefRepository,
    PostgresNoTradeRepository,
    PostgresRoutineStateRepository,
    PostgresTradingDayRepository,
    PostgresWatchlistRepository,
)
from infrastructure.statistics import PostgresRegulatorRepository

_logger = get_logger("runtime")

SessionFactory = async_sessionmaker[AsyncSession]


def _session_source(session: AsyncSession) -> PersistedSessionContext:
    """Faits de journee relus en base pour les controles de session.

    Sans cette source, les controles metier resteraient « visibles mais non
    evaluables » : le Risk Engine les rapporterait `None` et n'aurait aucun
    moyen de refuser une entree hors watchlist. La brancher est ce qui les
    rend opposables (plan §11.7).
    """
    return PersistedSessionContext(
        days=PostgresTradingDayRepository(session),
        watchlists=PostgresWatchlistRepository(session),
        plans=PostgresConditionalPlanRepository(session),
        briefs=PostgresMorningBriefRepository(session),
        regulator=PostgresRegulatorRepository(session),
    )


def _risk_service(session: AsyncSession, settings: Settings) -> RiskService:
    return RiskService(
        PostgresRiskStateRepository(session),
        PostgresRiskEvaluationRepository(session),
        config=DEFAULT_CONFIG,
        reference_equity=Money(
            amount=settings.risk_reference_equity,
            currency=settings.risk_account_currency,
        ),
        signing_key=settings.execution_signing_key,
        session_source=_session_source(session),
    )


# ---------------------------------------------------------------- demarrage


async def run_startup_checks(
    engine: AsyncEngine, factory: SessionFactory, settings: Settings
) -> StartupReport:
    """Sequence de PLAN section 123, executee avant toute activite.

    La reconciliation broker est absente tant que le connecteur n'existe pas
    (broker-audit section 8) : les verifications concernees repondent
    `SKIPPED`, ce qui bloque le trading sans pretendre a une incoherence.
    """

    async def probe() -> HealthState:
        health = await check_database(engine, timeout_seconds=settings.health_check_timeout_seconds)
        return health.state

    async with session_scope(factory) as session:
        sequence = BootSequence(
            _risk_service(session, settings),
            database=probe,
            clock=PostgresReferenceClock(engine),
            executions=None,
            reconciliation=None,
            watch_conditions=PostgresWatchConditionRepository(session),
            setups=PostgresSetupRepository(session),
            events=PostgresEventRepository(session),
        )
        report = await sequence.run()

    _logger.info(
        "sequence de demarrage terminee",
        trading_enabled=report.trading_enabled,
        kill_switch=report.kill_switch_engaged,
        halted=report.halted,
        blocking=[check.check.value for check in report.failures],
    )
    return report


# ------------------------------------------------------------------ boucles


async def _loop(
    name: str,
    factory: SessionFactory,
    tick: Callable[[AsyncSession], Awaitable[None]],
    *,
    interval_seconds: float,
    stop: asyncio.Event,
) -> None:
    """Boucle generique : un tour = une transaction.

    Une exception est journalisee par **type** puis avalee : un service de
    fond doit survivre a une coupure de base et reessayer au tour suivant
    (MASTER section 27). Les messages des pilotes contiennent la DSN, mot de
    passe compris.
    """
    _logger.info("service demarre", service=name, interval=interval_seconds)
    while not stop.is_set():
        try:
            async with session_scope(factory) as session:
                await tick(session)
        except Exception as exc:  # noqa: BLE001 - un service de fond ne meurt pas
            _logger.error("tour en echec", service=name, error_type=type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
        except TimeoutError:
            continue
    _logger.info("service arrete", service=name)


async def run_watcher(
    factory: SessionFactory,
    settings: Settings,
    *,
    config: WatcherConfig | None = None,
    stop: asyncio.Event | None = None,
) -> None:
    """Surveillance 24/7 (PLAN section 91). N'appelle jamais Hermes."""
    settings_config = config or WatcherConfig()
    # Aucun connecteur broker reel : la sonde de sante broker resterait
    # muette de toute facon, on la desactive explicitement.
    watcher_config = settings_config.model_copy(update={"check_broker_health": False})

    async def tick(session: AsyncSession) -> None:
        candles = PostgresCandleRepository(session)
        watcher = Watcher(
            PostgresWatchConditionRepository(session),
            PostgresEventRepository(session),
            CandleSnapshotSource(candles, config=watcher_config),
            config=watcher_config,
            broker=None,
        )
        report = await watcher.run_once()
        _logger.info(
            "tour de surveillance",
            conditions=report.conditions_evaluated,
            triggered=report.triggered,
            published=report.events_published,
        )

    await _loop(
        "watcher",
        factory,
        tick,
        interval_seconds=watcher_config.interval_seconds,
        stop=stop or asyncio.Event(),
    )


async def run_scheduler(
    factory: SessionFactory,
    settings: Settings,
    *,
    config: SchedulerConfig | None = None,
    stop: asyncio.Event | None = None,
) -> None:
    """Taches periodiques (FONCTIONNEMENT section 8).

    `reconciliation=None` tant que le connecteur broker n'existe pas ; le
    cycle journalier reste desactive par defaut tant qu'aucune invocation
    Hermes reelle n'a ete validee (P7-001).
    """
    scheduler_config = config or SchedulerConfig()

    async def tick(session: AsyncSession) -> None:
        scheduler = Scheduler(
            _risk_service(session, settings),
            PostgresEventRepository(session),
            config=scheduler_config,
            reconciliation=None,
            setups=PostgresSetupRepository(session),
            trigger=None,
        )
        report = await scheduler.tick()
        _logger.info(
            "tick de scheduler",
            daily_reset=report.daily_reset,
            setups_expired=report.setups_expired,
        )

    await _loop(
        "scheduler",
        factory,
        tick,
        interval_seconds=scheduler_config.tick_seconds,
        stop=stop or asyncio.Event(),
    )


async def run_event_worker(
    factory: SessionFactory,
    settings: Settings,
    *,
    config: WorkerConfig | None = None,
    stop: asyncio.Event | None = None,
) -> None:
    """Consommation de l'outbox et routage (PLAN section 92).

    `wake` reste `None` : le reveil d'Hermes suppose une invocation validee du
    binaire reel (P7-001). Sans lui, les evenements sont consommes, routes et
    traces — c'est exactement le mode `OBSERVE` de FONCTIONNEMENT section 42.
    """
    worker_config = (config or WorkerConfig()).model_copy(update={"wake_enabled": False})

    async def tick(session: AsyncSession) -> None:
        worker = EventWorker(
            PostgresEventRepository(session),
            _risk_service(session, settings),
            config=worker_config,
            wake=None,
            reconciliation=None,
            setups=PostgresSetupRepository(session),
            watches=PostgresWatchConditionRepository(session),
        )
        report = await worker.run_once()
        if report.claimed:
            _logger.info(
                "lot d'evenements",
                claimed=report.claimed,
                processed=report.processed,
                dead_lettered=report.dead_lettered,
            )

    await _loop(
        "event-worker",
        factory,
        tick,
        interval_seconds=worker_config.interval_seconds,
        stop=stop or asyncio.Event(),
    )


async def run_daily_routine(
    factory: SessionFactory,
    settings: Settings,
    *,
    config: RoutineOrchestratorConfig | None = None,
    stop: asyncio.Event | None = None,
) -> None:
    """Machine de journee (plan etape 12).

    Elle orchestre le temps ; Hermes reste le decideur. Les sondes qui
    dependent du connecteur broker absent (sante broker, spreads,
    reconciliation) sont passees a `None` : les verifications correspondantes
    repondent `SKIPPED` et la journee refuse de s'ouvrir en `OPEN`. C'est le
    comportement voulu tant que P5-006 n'est pas leve — une journee `OPEN`
    obtenue en ignorant des sondes serait un mensonge.
    """
    orchestrator_config = config or RoutineOrchestratorConfig()
    calendar = TradingCalendarService(DEFAULT_CONFIG.calendar)

    async def tick(session: AsyncSession) -> None:
        days = PostgresTradingDayRepository(session)
        jobs = RoutineJobs(
            _risk_service(session, settings),
            calendar,
            days,
            config=RoutineJobsConfig(),
            executions=None,
            reconciliation=None,
            broker=None,
            market_feed=None,
            macro_feed=None,
            spreads=None,
            candles=PostgresCandleRepository(session),
            no_trades=PostgresNoTradeRepository(session),
        )
        orchestrator = DailyRoutineOrchestrator(
            calendar,
            jobs,
            PostgresRoutineStateRepository(session),
            config=orchestrator_config,
            flat=None,
        )
        report = await orchestrator.tick()
        if report.jobs_run or report.failures:
            _logger.info(
                "tick de routine",
                phase=report.phase.value,
                jobs=list(report.jobs_run),
                failures=list(report.failures),
            )

    await _loop(
        "daily-routine",
        factory,
        tick,
        interval_seconds=orchestrator_config.tick_seconds,
        stop=stop or asyncio.Event(),
    )


# ------------------------------------------------------------------- entree

Service = Callable[[SessionFactory, Settings], Awaitable[None]]

SERVICES: dict[str, Service] = {
    "watcher": run_watcher,
    "scheduler": run_scheduler,
    "event-worker": run_event_worker,
    "daily-routine": run_daily_routine,
}


def _install_signal_handlers(stop: asyncio.Event) -> None:
    """Arret propre sur SIGTERM : le tour en cours se termine et valide.

    Docker envoie SIGTERM puis SIGKILL apres un delai. Sans ce relais, un
    `docker stop` interromprait la transaction au milieu d'un tour.
    """
    loop = asyncio.get_running_loop()
    for name in ("SIGTERM", "SIGINT"):
        received = getattr(signal, name, None)
        if received is None:  # pragma: no cover - Windows n'a pas SIGTERM
            continue
        try:
            loop.add_signal_handler(received, stop.set)
        except NotImplementedError:  # pragma: no cover - boucle proactor
            signal.signal(received, lambda *_: stop.set())


async def serve(service: str, settings: Settings | None = None) -> int:
    """Demarre un service de fond apres la sequence de verification.

    Retourne un code de sortie : `1` si la base est injoignable, car un
    service qui tourne sans base ne peut ni verifier, ni persister, ni se
    verrouiller — il vaut mieux que l'orchestrateur le redemarre.
    """
    resolved = settings or get_settings()
    configure_logging(
        service=resolved.service_name or service,
        level=resolved.log_level,
        output=resolved.log_format,
    )

    safety = evaluate_trading_safety(resolved)
    _logger.info(
        "demarrage",
        service=service,
        environment=resolved.environment.value,
        trading_status=safety.status.value,
        dependency=DEPENDENCY_NAME,
    )

    engine = create_engine(resolved)
    factory = create_session_factory(engine)
    try:
        report = await run_startup_checks(engine, factory, resolved)
        print(render_startup_report(report))  # noqa: T201 - destine aux logs du conteneur
        if report.halted:
            return 1

        stop = asyncio.Event()
        _install_signal_handlers(stop)
        runner = SERVICES[service]
        await runner(factory, resolved, stop=stop)  # type: ignore[call-arg]
    finally:
        await engine.dispose()
    return 0


__all__ = [
    "SERVICES",
    "SessionFactory",
    "run_daily_routine",
    "run_event_worker",
    "run_scheduler",
    "run_startup_checks",
    "run_watcher",
    "serve",
]
