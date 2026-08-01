"""Endpoints internes du Technical Engine (PLAN section 32).

    GET /technical/{pair}/{timeframe}/snapshot
    GET /technical/{pair}/multi-timeframe

Lecture seule : le service lit les bougies persistees, calcule et repond.
Il n'ecrit rien, ne decide rien et n'appelle aucun LLM.
"""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import ValidationError

from domain.clock import ensure_utc, utc_now
from domain.enums import Timeframe
from domain.models import Candle, Pair, TechnicalSnapshot
from engines.technical import TechnicalEngineConfig, build_snapshot
from infrastructure.logging import get_logger
from infrastructure.market_data import CandleRepository, PostgresCandleRepository

_logger = get_logger("technical-engine.routes")

router = APIRouter(prefix="/technical", tags=["technical"])


async def get_candle_repository(request: Request) -> AsyncIterator[CandleRepository]:
    """Depot de bougies lie a une session par requete (surchargeable en test)."""
    factory = request.app.state.session_factory
    async with factory() as session:
        yield PostgresCandleRepository(session)


def _engine_config(request: Request) -> TechnicalEngineConfig:
    config = getattr(request.app.state, "technical_config", None)
    if not isinstance(config, TechnicalEngineConfig):  # pragma: no cover - garde-fou
        msg = "technical_config absent de l'etat de l'application"
        raise RuntimeError(msg)
    return config


def _parse_pair(raw: str) -> Pair:
    try:
        return Pair(raw)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"paire invalide : {raw}",
        ) from exc


def _resolve_as_of(as_of: datetime | None) -> datetime:
    """Barriere temporelle du snapshot ; les datetimes naifs sont refuses."""
    if as_of is None:
        return utc_now()
    try:
        return ensure_utc(as_of)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="as_of doit etre timezone-aware (UTC)",
        ) from exc


CountParam = Annotated[
    int | None,
    Query(
        ge=50,
        le=2000,
        description="Nombre maximal de bougies chargees par timeframe.",
    ),
]


async def _fetch_or_503(
    repository: CandleRepository,
    pair: Pair,
    timeframe: Timeframe,
    *,
    as_of: datetime,
    limit: int,
) -> list[Candle]:
    """Lit le depot ; toute panne devient un 503 explicite.

    Capture large volontaire : les pilotes levent hors des hierarchies
    SQLAlchemy/OSError (ex. `asyncpg.InvalidPasswordError`). Seul le **type**
    est journalise et expose — les messages contiennent la DSN, mot de passe
    inclus (MASTER section 23).
    """
    try:
        return await repository.fetch_latest(pair, timeframe, as_of=as_of, limit=limit)
    except Exception as exc:
        _logger.error(
            "depot de bougies indisponible",
            error_type=type(exc).__name__,
            pair=str(pair),
            timeframe=timeframe.value,
        )
        raise HTTPException(
            status_code=503,
            detail=f"DATABASE_UNAVAILABLE: {type(exc).__name__}",
        ) from exc


@router.get(
    "/{pair_code}/multi-timeframe",
    response_model=TechnicalSnapshot,
    summary="Snapshot technique multi-timeframes (W1/D1/H4/H1)",
)
async def multi_timeframe_snapshot(
    pair_code: str,
    request: Request,
    repository: Annotated[CandleRepository, Depends(get_candle_repository)],
    as_of: datetime | None = None,
    count: CountParam = None,
) -> TechnicalSnapshot:
    pair = _parse_pair(pair_code)
    resolved_as_of = _resolve_as_of(as_of)
    config = _engine_config(request)
    limit = count or config.snapshot_candle_count

    series: dict[Timeframe, list[Candle]] = {}
    for timeframe in config.snapshot_timeframes:
        series[timeframe] = await _fetch_or_503(
            repository, pair, timeframe, as_of=resolved_as_of, limit=limit
        )

    if all(not candles for candles in series.values()):
        raise HTTPException(
            status_code=404,
            detail=f"NO_MARKET_DATA: aucune bougie pour {pair} a {resolved_as_of.isoformat()}",
        )

    return build_snapshot(pair, resolved_as_of, series, config=config)


@router.get(
    "/{pair_code}/{timeframe}/snapshot",
    response_model=TechnicalSnapshot,
    summary="Snapshot technique d'un timeframe",
)
async def timeframe_snapshot(
    pair_code: str,
    timeframe: Timeframe,
    request: Request,
    repository: Annotated[CandleRepository, Depends(get_candle_repository)],
    as_of: datetime | None = None,
    count: CountParam = None,
) -> TechnicalSnapshot:
    pair = _parse_pair(pair_code)
    resolved_as_of = _resolve_as_of(as_of)
    config = _engine_config(request)
    limit = count or config.snapshot_candle_count

    candles = await _fetch_or_503(repository, pair, timeframe, as_of=resolved_as_of, limit=limit)
    if not candles:
        raise HTTPException(
            status_code=404,
            detail=(
                f"NO_MARKET_DATA: aucune bougie {timeframe.value} pour {pair} "
                f"a {resolved_as_of.isoformat()}"
            ),
        )

    return build_snapshot(pair, resolved_as_of, {timeframe: candles}, config=config)
