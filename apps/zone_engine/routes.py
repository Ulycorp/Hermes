"""Endpoints du Zone Engine (MASTER section 38 : « exploitables par API »).

    GET  /zones/{pair}                    carte multi-timeframes
    GET  /zones/{pair}/{timeframe}        zones d'un timeframe
    POST /zones/{pair}/obstacles          zones entre entree et objectif

Lecture seule : le service lit les bougies, calcule et repond. Il n'ecrit
rien, ne decide rien et n'appelle aucun LLM.
"""

from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, ValidationError

from domain.clock import ensure_utc, utc_now
from domain.enums import Direction, Timeframe
from domain.models import Candle, ObstacleReport, Pair, Price, TimeframeZones, ZoneMap
from engines.technical import TechnicalEngineConfig
from engines.zones import ZoneEngineConfig, build_zone_map, find_obstacles
from infrastructure.logging import get_logger
from infrastructure.market_data import CandleRepository, PostgresCandleRepository

_logger = get_logger("zone-engine.routes")

router = APIRouter(prefix="/zones", tags=["zones"])


class ObstacleRequest(BaseModel):
    """Corps de la requete d'analyse d'obstacles."""

    model_config = ConfigDict(extra="forbid")

    direction: Direction
    entry: Price
    target: Price
    stop: Price | None = None
    as_of: datetime | None = None


async def get_candle_repository(request: Request) -> AsyncIterator[CandleRepository]:
    """Depot de bougies lie a une session par requete (surchargeable en test)."""
    factory = request.app.state.session_factory
    async with factory() as session:
        yield PostgresCandleRepository(session)


def _zone_config(request: Request) -> ZoneEngineConfig:
    config = getattr(request.app.state, "zone_config", None)
    if not isinstance(config, ZoneEngineConfig):  # pragma: no cover - garde-fou
        msg = "zone_config absent de l'etat de l'application"
        raise RuntimeError(msg)
    return config


def _technical_config(request: Request) -> TechnicalEngineConfig:
    config = getattr(request.app.state, "technical_config", None)
    if not isinstance(config, TechnicalEngineConfig):  # pragma: no cover - garde-fou
        msg = "technical_config absent de l'etat de l'application"
        raise RuntimeError(msg)
    return config


def _parse_pair(raw: str) -> Pair:
    try:
        return Pair(raw)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=f"paire invalide : {raw}") from exc


def _resolve_as_of(as_of: datetime | None) -> datetime:
    if as_of is None:
        return utc_now()
    try:
        return ensure_utc(as_of)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="as_of doit etre timezone-aware (UTC)") from exc


CountParam = Annotated[
    int | None,
    Query(ge=50, le=2000, description="Nombre maximal de bougies chargees par timeframe."),
]


async def _load_series(
    repository: CandleRepository,
    pair: Pair,
    timeframes: tuple[Timeframe, ...],
    *,
    as_of: datetime,
    limit: int,
) -> dict[Timeframe, list[Candle]]:
    """Charge les series ; toute panne du depot devient un 503 explicite.

    Capture large volontaire : les pilotes levent hors des hierarchies
    SQLAlchemy/OSError. Seul le **type** est expose — les messages
    contiennent la DSN, mot de passe inclus (MASTER section 23).
    """
    series: dict[Timeframe, list[Candle]] = {}
    for timeframe in timeframes:
        try:
            series[timeframe] = await repository.fetch_latest(
                pair, timeframe, as_of=as_of, limit=limit
            )
        except Exception as exc:
            _logger.error(
                "depot de bougies indisponible",
                error_type=type(exc).__name__,
                pair=str(pair),
                timeframe=timeframe.value,
            )
            raise HTTPException(
                status_code=503, detail=f"DATABASE_UNAVAILABLE: {type(exc).__name__}"
            ) from exc
    return series


def _reject_incoherent_scenario(payload: "ObstacleRequest") -> None:
    """Refuse un objectif place du mauvais cote de l'entree."""
    entry = payload.entry.value
    target = payload.target.value
    if payload.direction is Direction.LONG and target <= entry:
        raise HTTPException(
            status_code=422,
            detail=f"scenario LONG incoherent : target {target} <= entry {entry}",
        )
    if payload.direction is Direction.SHORT and target >= entry:
        raise HTTPException(
            status_code=422,
            detail=f"scenario SHORT incoherent : target {target} >= entry {entry}",
        )


def _require_data(series: dict[Timeframe, list[Candle]], pair: Pair, as_of: datetime) -> None:
    if all(not candles for candles in series.values()):
        raise HTTPException(
            status_code=404,
            detail=f"NO_MARKET_DATA: aucune bougie pour {pair} a {as_of.isoformat()}",
        )


async def _build_map(
    request: Request,
    repository: CandleRepository,
    pair: Pair,
    *,
    as_of: datetime,
    count: int | None,
    timeframes: tuple[Timeframe, ...] | None = None,
) -> ZoneMap:
    zone_config = _zone_config(request)
    technical_config = _technical_config(request)
    selected = timeframes or zone_config.zone_timeframes
    limit = count or zone_config.candle_count

    series = await _load_series(repository, pair, selected, as_of=as_of, limit=limit)
    _require_data(series, pair, as_of)

    effective = (
        zone_config
        if timeframes is None
        else zone_config.model_copy(update={"zone_timeframes": timeframes})
    )
    return build_zone_map(pair, as_of, series, config=effective, technical_config=technical_config)


@router.get(
    "/{pair_code}",
    response_model=ZoneMap,
    summary="Carte des zones multi-timeframes (W1/D1/H4/H1)",
)
async def zone_map(
    pair_code: str,
    request: Request,
    repository: Annotated[CandleRepository, Depends(get_candle_repository)],
    as_of: datetime | None = None,
    count: CountParam = None,
) -> ZoneMap:
    pair = _parse_pair(pair_code)
    return await _build_map(request, repository, pair, as_of=_resolve_as_of(as_of), count=count)


@router.get(
    "/{pair_code}/{timeframe}",
    response_model=TimeframeZones,
    summary="Zones d'un timeframe",
)
async def timeframe_zones(
    pair_code: str,
    timeframe: Timeframe,
    request: Request,
    repository: Annotated[CandleRepository, Depends(get_candle_repository)],
    as_of: datetime | None = None,
    count: CountParam = None,
) -> TimeframeZones:
    """Zones d'un seul timeframe.

    Les scores different legerement de ceux de la carte complete : sans les
    autres timeframes, la composante de confluence vaut zero. Pour un score
    comparable a celui utilise en decision, interroger `/zones/{pair}`.
    """
    pair = _parse_pair(pair_code)
    built = await _build_map(
        request,
        repository,
        pair,
        as_of=_resolve_as_of(as_of),
        count=count,
        timeframes=(timeframe,),
    )
    return built.timeframes[timeframe]


@router.post(
    "/{pair_code}/obstacles",
    response_model=ObstacleReport,
    summary="Zones situees entre l'entree et l'objectif",
)
async def obstacles(
    pair_code: str,
    payload: ObstacleRequest,
    request: Request,
    repository: Annotated[CandleRepository, Depends(get_candle_repository)],
    count: CountParam = None,
) -> ObstacleReport:
    """Verification obligatoire de l'espace jusqu'au TP (strategie §6).

    Ne renvoie aucune decision : la reponse decrit ce qui se trouve sur le
    trajet et l'objectif geometrique avant le premier obstacle.
    """
    pair = _parse_pair(pair_code)
    resolved_as_of = _resolve_as_of(payload.as_of)
    # Coherence du scenario verifiee avant tout acces base : une entree
    # malformee doit produire la meme erreur, que la base reponde ou non.
    _reject_incoherent_scenario(payload)
    built = await _build_map(request, repository, pair, as_of=resolved_as_of, count=count)

    # ATR du timeframe le plus fin : c'est l'echelle de volatilite de
    # l'execution, coherente avec `reference_price` de la carte. Un ATR
    # Weekly ecraserait toutes les distances.
    reference_atr: Decimal | None = None
    available = [
        view for view in built.timeframes.values() if view.atr is not None and view.candle_count > 0
    ]
    if available:
        finest = min(available, key=lambda view: view.timeframe.duration)
        reference_atr = finest.atr

    try:
        return find_obstacles(
            pair,
            payload.direction,
            payload.entry,
            payload.target,
            built.all_zones(),
            stop=payload.stop,
            atr=reference_atr,
            config=_zone_config(request),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
