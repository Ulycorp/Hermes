"""Endpoints du Risk Engine (PLAN section 58).

    POST /risk/evaluate
    POST /risk/size
    GET  /risk/state
    GET  /risk/budget
    GET  /risk/slots
    POST /risk/kill-switch

**Aucun endpoint `override_limits`, ni aucun endpoint mutant les compteurs**
(RISK-023) : les transitions (placement, execution, cloture) sont des appels
internes reserves a l'Execution Gateway (phase 5) et au Watcher (phase 9).
Un test verifie que la surface OpenAPI se limite exactement a ces routes.
"""

from collections.abc import AsyncIterator, Awaitable
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from domain.enums import RiskLockState
from domain.models import (
    InstrumentMetadata,
    Money,
    PortfolioContext,
    PositionSize,
    Price,
    RiskEvaluation,
    RiskState,
    TradeProposal,
)
from engines.risk import calculate_position_size, remaining_budget, remaining_budget_pct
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

_logger = get_logger("risk-engine.routes")

router = APIRouter(prefix="/risk", tags=["risk"])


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


async def get_risk_service(request: Request) -> AsyncIterator[RiskService]:
    """Service lie a une session par requete (surchargeable en test)."""
    factory = request.app.state.session_factory
    settings = request.app.state.settings
    config = request.app.state.risk_config
    async with factory() as session:
        yield RiskService(
            PostgresRiskStateRepository(session),
            PostgresRiskEvaluationRepository(session),
            config=config,
            reference_equity=Money(
                amount=settings.risk_reference_equity,
                currency=settings.risk_account_currency,
            ),
            session_source=_session_source(session),
        )


ServiceDep = Annotated[RiskService, Depends(get_risk_service)]


class EvaluateRequest(BaseModel):
    """Corps de `POST /risk/evaluate`.

    `instrument` est fourni par l'appelant tant que l'audit broker (phase 0)
    n'a pas branche une source interne de metadonnees et de taux.
    """

    model_config = ConfigDict(extra="forbid")

    proposal: TradeProposal
    portfolio: PortfolioContext | None = None
    instrument: InstrumentMetadata | None = None


class SizeRequest(BaseModel):
    """Corps de `POST /risk/size` (PLAN section 58 : calculate_position_size)."""

    model_config = ConfigDict(extra="forbid")

    risk_pct: Decimal
    entry: Price
    stop: Price
    instrument: InstrumentMetadata


class BudgetResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    business_date: str
    currency: str
    daily_risk_limit: Decimal
    daily_risk_reserved: Decimal
    daily_realized_loss: Decimal
    remaining: Decimal
    remaining_pct: Decimal
    lock_state: RiskLockState


class SlotsResponse(BaseModel):
    """Slots disponibles (sheet section 26)."""

    model_config = ConfigDict(extra="forbid")

    slots_by_day: int
    slots_by_portfolio: int
    available_new_trades: int
    lock_state: RiskLockState


class KillSwitchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    engage: bool
    reason: str = Field(min_length=5, max_length=255)
    #: La levee exige une confirmation explicite (sheet section 57 :
    #: « jusqu'a validation du systeme »).
    confirm_release: Literal["RELEASE_KILL_SWITCH"] | None = None


async def _guard_database[T](call: Awaitable[T]) -> T:
    """Toute panne du depot devient un 503 explicite, sans fuite de DSN."""
    try:
        return await call
    except HTTPException:
        raise
    except Exception as exc:
        _logger.error("depot risk indisponible", error_type=type(exc).__name__)
        raise HTTPException(
            status_code=503, detail=f"DATABASE_UNAVAILABLE: {type(exc).__name__}"
        ) from exc


@router.post("/evaluate", response_model=RiskEvaluation, summary="Evaluer une proposition")
async def evaluate(payload: EvaluateRequest, service: ServiceDep) -> RiskEvaluation:
    """Verdict APPROVED/REJECTED, persiste dans les deux cas (sheet §52)."""
    return await _guard_database(
        service.evaluate(
            payload.proposal,
            portfolio=payload.portfolio,
            instrument=payload.instrument,
        )
    )


@router.post("/size", response_model=PositionSize, summary="Calculer une taille")
async def size(payload: SizeRequest, service: ServiceDep) -> PositionSize:
    """Sizing depuis le stop (RISK-011), au niveau de risque demande.

    Le niveau doit etre l'un des trois autorises (RISK-003) ; l'equity est
    celle de la journee courante, jamais fournie par l'appelant (RISK-030).
    """
    config = service.config
    if payload.risk_pct not in config.allowed_risk_levels:
        allowed = ", ".join(str(level) for level in config.allowed_risk_levels)
        raise HTTPException(
            status_code=422,
            detail=f"risk_pct invalide : {payload.risk_pct} (autorises : {allowed}) [RISK-003]",
        )
    state = await _guard_database(service.current_state())
    try:
        return calculate_position_size(
            equity=state.reference_equity,
            risk_pct=payload.risk_pct,
            entry=payload.entry,
            stop=payload.stop,
            instrument=payload.instrument,
            slippage_buffer_ratio=config.slippage_buffer_ratio,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/state", response_model=RiskState, summary="Etat journalier")
async def state(service: ServiceDep) -> RiskState:
    return await _guard_database(service.current_state())


@router.get("/budget", response_model=BudgetResponse, summary="Budget journalier")
async def budget(service: ServiceDep) -> BudgetResponse:
    current = await _guard_database(service.current_state())
    remaining = remaining_budget(current)
    return BudgetResponse(
        business_date=current.business_date.isoformat(),
        currency=current.reference_equity.currency,
        daily_risk_limit=current.daily_risk_limit.amount,
        daily_risk_reserved=current.daily_risk_reserved.amount,
        daily_realized_loss=current.daily_realized_loss.amount,
        remaining=remaining.amount,
        remaining_pct=remaining_budget_pct(current),
        lock_state=current.lock_state,
    )


@router.get("/slots", response_model=SlotsResponse, summary="Slots de trade restants")
async def slots(service: ServiceDep) -> SlotsResponse:
    current = await _guard_database(service.current_state())
    config = service.config
    by_day = max(0, config.max_new_trades_per_day - current.new_trades_today)
    by_portfolio = max(0, config.max_open_positions - current.open_positions)
    blocked = current.lock_state in {
        RiskLockState.LOCKED_WIN,
        RiskLockState.LOCKED_TWO_LOSSES,
        RiskLockState.LOCKED_RISK_BUDGET,
        RiskLockState.KILL_SWITCH,
    }
    available = 0 if blocked else min(by_day, by_portfolio)
    return SlotsResponse(
        slots_by_day=by_day,
        slots_by_portfolio=by_portfolio,
        available_new_trades=available,
        lock_state=current.lock_state,
    )


@router.post("/kill-switch", response_model=RiskState, summary="Kill switch")
async def kill_switch(payload: KillSwitchRequest, service: ServiceDep) -> RiskState:
    """Engage (toujours possible) ou leve (confirmation explicite) le kill switch."""
    if not payload.engage and payload.confirm_release != "RELEASE_KILL_SWITCH":
        raise HTTPException(
            status_code=422,
            detail="la levee exige confirm_release='RELEASE_KILL_SWITCH' [RISK-021]",
        )
    return await _guard_database(
        service.set_kill_switch(engaged=payload.engage, reason=payload.reason)
    )
