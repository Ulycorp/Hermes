"""Technical Analysis MCP (MASTER section 8.3, PLAN section 70).

    « Les fonctions doivent etre deterministes. »

Le serveur ne calcule rien lui-meme : il appelle les moteurs des phases 2 et
3. C'est la garantie qu'un outil et l'endpoint HTTP correspondant ne peuvent
pas diverger — et que la barriere anti look-ahead (`prepare_series`) reste
unique dans tout le systeme.

Consequence directe de PLAN section 84 (« le Technical Agent ne doit jamais
recalculer l'indicateur a partir d'un texte ») : ces outils sont la seule
source d'indicateurs pour un agent.
"""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel

from domain.clock import utc_now
from domain.enums import Timeframe
from domain.models import (
    Candle,
    ObstacleReport,
    Pair,
    TechnicalSnapshot,
    TimeframeTechnicals,
    ZoneMap,
)
from engines.technical import (
    TechnicalEngineConfig,
    build_snapshot,
    build_timeframe_technicals,
    reward_risk_ratio,
)
from engines.zones import ZoneEngineConfig, build_zone_map, find_obstacles
from mcp.common import AccessLevel, Handler, MCPServer, Role, ToolSpec
from mcp.common.ports import CandleReadPort
from mcp.technical_analysis.models import (
    AtrReport,
    BollingerReport,
    ConfirmationReport,
    DowReport,
    EmaReport,
    IndicatorReport,
    MultiTimeframeQuery,
    PatternReport,
    RsiReport,
    SetupMetrics,
    SetupMetricsQuery,
    SwingReport,
    TimeframeQuery,
)

SERVER_NAME = "technical-analysis"

#: Le Technical Agent en est le premier client (PLAN section 84) ; Hermes, la
#: relecture, le post-trade et le Watcher en ont besoin. Le Portfolio Agent
#: « s'appuie sur Portfolio Engine » (PLAN section 85), pas sur celui-ci ;
#: l'Execution Gateway ne raisonne pas (moindre privilege).
_READERS: frozenset[Role] = frozenset(
    {
        Role.HERMES,
        Role.TECHNICAL_AGENT,
        Role.REVIEW_AGENT,
        Role.POST_TRADE_AGENT,
        Role.WATCHER,
    }
)


def _tool(
    name: str,
    description: str,
    input_model: type[BaseModel],
    output_model: type[BaseModel],
) -> ToolSpec:
    return ToolSpec(
        name=name,
        server=SERVER_NAME,
        description=description,
        access=AccessLevel.READ,
        input_model=input_model,
        output_model=output_model,
        allowed_roles=_READERS,
    )


TOOLS: tuple[ToolSpec, ...] = (
    _tool(
        "get_swings",
        "Swings confirmes d'un timeframe ; chacun porte son confirmed_at.",
        TimeframeQuery,
        SwingReport,
    ),
    _tool(
        "get_dow_structure",
        "Structure de Dow (regime, derniers extremes, rupture de structure).",
        TimeframeQuery,
        DowReport,
    ),
    _tool(
        "get_zones",
        "Carte des zones multi-timeframes avec confluence et score.",
        MultiTimeframeQuery,
        ZoneMap,
    ),
    _tool("get_ema", "EMA 20/50/200 et alignement.", TimeframeQuery, EmaReport),
    _tool("get_atr", "ATR et etat de volatilite par percentile.", TimeframeQuery, AtrReport),
    _tool("get_rsi", "RSI et direction du momentum.", TimeframeQuery, RsiReport),
    _tool("get_bollinger", "Bandes de Bollinger et compression.", TimeframeQuery, BollingerReport),
    _tool(
        "get_candlestick_patterns",
        "Figures de chandelier detectees sur les dernieres bougies cloturees.",
        TimeframeQuery,
        PatternReport,
    ),
    _tool(
        "get_confirmation_state",
        "Verdict de la bougie de confirmation sur la figure precedente.",
        TimeframeQuery,
        ConfirmationReport,
    ),
    _tool(
        "get_indicators",
        "Bloc complet d'indicateurs d'un timeframe.",
        TimeframeQuery,
        IndicatorReport,
    ),
    _tool(
        "get_technical_snapshot",
        "Snapshot technique multi-timeframes (W1/D1/H4/H1).",
        MultiTimeframeQuery,
        TechnicalSnapshot,
    ),
    _tool(
        "evaluate_setup_metrics",
        "Geometrie d'un setup : distances, R/R mesure et obstacles entre entree et objectif.",
        SetupMetricsQuery,
        SetupMetrics,
    ),
)


def build_technical_analysis_server(
    candles_port: CandleReadPort,
    *,
    technical_config: TechnicalEngineConfig | None = None,
    zone_config: ZoneEngineConfig | None = None,
) -> MCPServer:
    """Assemble le serveur au-dessus des moteurs technique et zones."""
    technical = technical_config or TechnicalEngineConfig()
    zones_config = zone_config or ZoneEngineConfig()

    async def _candles(
        pair: Pair, timeframe: Timeframe, *, as_of: datetime, limit: int
    ) -> list[Candle]:
        return await candles_port.fetch_latest(pair, timeframe, as_of=as_of, limit=limit)

    async def _technicals(args: TimeframeQuery) -> tuple[datetime, TimeframeTechnicals]:
        as_of = args.as_of or utc_now()
        candles = await _candles(args.pair, args.timeframe, as_of=as_of, limit=args.count)
        view = build_timeframe_technicals(
            candles, pair=args.pair, timeframe=args.timeframe, as_of=as_of, config=technical
        )
        return as_of, view

    async def _series(
        pair: Pair, timeframes: Sequence[Timeframe], *, as_of: datetime, limit: int
    ) -> dict[Timeframe, list[Candle]]:
        series: dict[Timeframe, list[Candle]] = {}
        for timeframe in timeframes:
            series[timeframe] = await _candles(pair, timeframe, as_of=as_of, limit=limit)
        return series

    def _base(
        args: TimeframeQuery, as_of: datetime, view: TimeframeTechnicals
    ) -> dict[str, object]:
        return {
            "pair": args.pair,
            "timeframe": args.timeframe,
            "as_of": as_of,
            "candle_count": view.candle_count,
            "warnings": view.warnings,
        }

    async def get_swings(args: TimeframeQuery) -> SwingReport:
        as_of, view = await _technicals(args)
        return SwingReport(**_base(args, as_of, view), swings=view.swings)

    async def get_dow_structure(args: TimeframeQuery) -> DowReport:
        as_of, view = await _technicals(args)
        return DowReport(**_base(args, as_of, view), dow=view.dow)

    async def get_ema(args: TimeframeQuery) -> EmaReport:
        as_of, view = await _technicals(args)
        return EmaReport(**_base(args, as_of, view), ema=view.ema)

    async def get_atr(args: TimeframeQuery) -> AtrReport:
        as_of, view = await _technicals(args)
        return AtrReport(**_base(args, as_of, view), atr=view.atr, volatility=view.volatility)

    async def get_rsi(args: TimeframeQuery) -> RsiReport:
        as_of, view = await _technicals(args)
        return RsiReport(**_base(args, as_of, view), rsi=view.rsi)

    async def get_bollinger(args: TimeframeQuery) -> BollingerReport:
        as_of, view = await _technicals(args)
        return BollingerReport(**_base(args, as_of, view), bollinger=view.bollinger)

    async def get_candlestick_patterns(args: TimeframeQuery) -> PatternReport:
        as_of, view = await _technicals(args)
        return PatternReport(**_base(args, as_of, view), patterns=view.patterns, signal=view.signal)

    async def get_confirmation_state(args: TimeframeQuery) -> ConfirmationReport:
        as_of, view = await _technicals(args)
        signal = view.signal
        return ConfirmationReport(
            **_base(args, as_of, view),
            confirmation=signal.confirmation if signal else None,
            pattern=signal.pattern if signal else None,
        )

    async def get_indicators(args: TimeframeQuery) -> IndicatorReport:
        as_of, view = await _technicals(args)
        return IndicatorReport(
            **_base(args, as_of, view),
            ema=view.ema,
            atr=view.atr,
            rsi=view.rsi,
            bollinger=view.bollinger,
            volatility=view.volatility,
            last_close=view.last_close,
        )

    async def get_technical_snapshot(args: MultiTimeframeQuery) -> TechnicalSnapshot:
        as_of = args.as_of or utc_now()
        series = await _series(
            args.pair, technical.snapshot_timeframes, as_of=as_of, limit=args.count
        )
        return build_snapshot(args.pair, as_of, series, config=technical)

    async def get_zones(args: MultiTimeframeQuery) -> ZoneMap:
        as_of = args.as_of or utc_now()
        series = await _series(
            args.pair, zones_config.zone_timeframes, as_of=as_of, limit=args.count
        )
        return build_zone_map(
            args.pair, as_of, series, config=zones_config, technical_config=technical
        )

    async def evaluate_setup_metrics(args: SetupMetricsQuery) -> SetupMetrics:
        as_of = args.as_of or utc_now()
        series = await _series(
            args.pair, zones_config.zone_timeframes, as_of=as_of, limit=args.count
        )
        zone_map = build_zone_map(
            args.pair, as_of, series, config=zones_config, technical_config=technical
        )
        all_zones = [zone for view in zone_map.timeframes.values() for zone in view.zones]
        atr = _reference_atr(zone_map)

        report: ObstacleReport = find_obstacles(
            args.pair,
            args.direction,
            args.entry,
            args.target,
            all_zones,
            stop=args.stop,
            atr=atr,
            config=zones_config,
        )
        return SetupMetrics(
            pair=args.pair,
            direction=args.direction,
            as_of=as_of,
            entry=args.entry,
            stop=args.stop,
            target=args.target,
            stop_distance=args.entry.distance_to(args.stop),
            target_distance=args.entry.distance_to(args.target),
            reward_risk=reward_risk_ratio(args.entry.value, args.stop.value, args.target.value),
            atr=atr,
            obstacles=report,
            warnings=list(zone_map.warnings),
        )

    handlers: dict[str, Handler] = {
        "get_swings": get_swings,
        "get_dow_structure": get_dow_structure,
        "get_zones": get_zones,
        "get_ema": get_ema,
        "get_atr": get_atr,
        "get_rsi": get_rsi,
        "get_bollinger": get_bollinger,
        "get_candlestick_patterns": get_candlestick_patterns,
        "get_confirmation_state": get_confirmation_state,
        "get_indicators": get_indicators,
        "get_technical_snapshot": get_technical_snapshot,
        "evaluate_setup_metrics": evaluate_setup_metrics,
    }
    return MCPServer(SERVER_NAME, TOOLS, handlers)


def _reference_atr(zone_map: ZoneMap) -> Decimal | None:
    """ATR du timeframe le plus fin disponible dans la carte."""
    available = [view for view in zone_map.timeframes.values() if view.atr is not None]
    if not available:
        return None
    finest = min(available, key=lambda view: view.timeframe.duration)
    return finest.atr
