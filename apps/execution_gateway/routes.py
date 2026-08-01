"""Endpoints de l'Execution Gateway (MASTER section 9).

    POST /execution/execute      execute une requete approuvee
    POST /execution/modify       modifie stop/target d'une position ouverte
    POST /execution/close        ferme une position
    POST /execution/reconcile    compare l'etat local et l'etat broker
    GET  /execution/positions    positions ouvertes suivies localement

Aucun endpoint ne contourne le jeton d'approbation, et aucun autre service
du systeme n'expose d'ecriture broker (EXEC-009).
"""

from collections.abc import AsyncIterator, Awaitable
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from domain.models import (
    CloseRequest,
    ExecutionRequest,
    ExecutionResult,
    ModificationRequest,
    Money,
    Position,
    ReconciliationReport,
)
from gateways.execution import ExecutionGateway, ReconciliationService
from infrastructure.broker import BrokerAdapter
from infrastructure.execution import ExecutionRepository, PostgresExecutionRepository
from infrastructure.logging import get_logger
from infrastructure.risk import (
    PersistedSessionContext,
    PostgresRiskEvaluationRepository,
    PostgresRiskStateRepository,
    RiskService,
)
from infrastructure.routine import (
    PostgresConditionalPlanRepository,
    PostgresMorningBriefRepository,
    PostgresTradingDayRepository,
    PostgresWatchlistRepository,
)
from infrastructure.statistics import PostgresRegulatorRepository

_logger = get_logger("execution-gateway.routes")

router = APIRouter(prefix="/execution", tags=["execution"])


@dataclass(frozen=True)
class GatewayContext:
    """Dependances assemblees pour une requete.

    Conteneur d'injection interne, pas un contrat reseau : une dataclass
    plutot qu'un modele Pydantic, pour que les tests puissent injecter
    n'importe quelle implementation de `ExecutionRepository`.
    """

    gateway: ExecutionGateway
    reconciliation: ReconciliationService
    repository: ExecutionRepository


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


async def get_context(request: Request) -> AsyncIterator[GatewayContext]:
    """Contexte lie a une session par requete (surchargeable en test)."""
    factory = request.app.state.session_factory
    settings = request.app.state.settings
    broker: BrokerAdapter = request.app.state.broker
    async with factory() as session:
        repository = PostgresExecutionRepository(session)
        risk = RiskService(
            PostgresRiskStateRepository(session),
            PostgresRiskEvaluationRepository(session),
            config=request.app.state.risk_config,
            reference_equity=Money(
                amount=settings.risk_reference_equity,
                currency=settings.risk_account_currency,
            ),
            signing_key=settings.execution_signing_key,
            session_source=_session_source(session),
        )
        yield GatewayContext(
            gateway=ExecutionGateway(repository, broker, risk, settings=settings),
            reconciliation=ReconciliationService(repository, broker, risk),
            repository=repository,
        )


ContextDep = Annotated[GatewayContext, Depends(get_context)]


async def _guard_database[T](call: Awaitable[T]) -> T:
    """Toute panne de dependance devient un 503, sans fuite de DSN."""
    try:
        return await call
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("dependance indisponible", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=503, detail=f"DATABASE_UNAVAILABLE: {type(exc).__name__}"
        ) from exc


@router.post("/execute", response_model=ExecutionResult, summary="Executer une requete approuvee")
async def execute(payload: ExecutionRequest, context: ContextDep) -> ExecutionResult:
    """Verifie le jeton puis transmet au broker.

    Le refus est un resultat, pas une erreur HTTP : la reponse porte
    toujours `outcome`, `reason` et `failed_rules` pour l'audit.
    """
    return await _guard_database(context.gateway.execute(payload))


@router.post("/modify", response_model=ExecutionResult, summary="Modifier stop/target")
async def modify(payload: ModificationRequest, context: ContextDep) -> ExecutionResult:
    """Un stop ne peut jamais etre eloigne (EXEC-014) ; aucune taille modifiable."""
    return await _guard_database(context.gateway.modify(payload))


@router.post("/close", response_model=ExecutionResult, summary="Fermer une position")
async def close(payload: CloseRequest, context: ContextDep) -> ExecutionResult:
    """Cloture idempotente : une position deja fermee renvoie DUPLICATE."""
    return await _guard_database(context.gateway.close(payload))


@router.post(
    "/reconcile", response_model=ReconciliationReport, summary="Reconcilier local et broker"
)
async def reconcile(context: ContextDep) -> ReconciliationReport:
    """Toute incoherence engage le kill switch (EXEC-013)."""
    return await _guard_database(context.reconciliation.reconcile())


@router.get("/positions", response_model=list[Position], summary="Positions ouvertes locales")
async def positions(context: ContextDep) -> list[Position]:
    return await _guard_database(context.repository.list_open_positions())
