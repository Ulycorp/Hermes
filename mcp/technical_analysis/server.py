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
from typing import Final

from pydantic import BaseModel

from domain.clock import utc_now
from domain.enums import Direction, IntradaySetupType, Timeframe
from domain.models import (
    Candle,
    IntradayMap,
    IntradaySetupCandidate,
    ObstacleReport,
    Pair,
    PostNewsLevels,
    SessionRange,
    SessionVwap,
    TechnicalSnapshot,
    TimeframeTechnicals,
    Zone,
    ZoneMap,
)
from engines.calendar import ScheduledEvent, TradingCalendarService
from engines.intraday import (
    DEFAULT_INTRADAY_CONFIG,
    IntradayEngineConfig,
    asia_range,
    build_intraday_map,
    detect_asia_continuation,
    detect_asia_range_breakout_retest,
    detect_intraday_level_pullback,
    detect_sweep_reclaim,
    session_vwap,
)
from engines.postnews import (
    DEFAULT_POSTNEWS_CONFIG,
    PostNewsEngineConfig,
    compute_post_news_levels,
)
from engines.technical import (
    TechnicalEngineConfig,
    build_snapshot,
    build_timeframe_technicals,
    reward_risk_ratio,
)
from engines.zones import ZoneEngineConfig, build_zone_map, find_obstacles
from mcp.common import AccessLevel, Handler, MCPServer, Role, ToolSpec, source_unavailable
from mcp.common.models import ScheduledEventInput
from mcp.common.ports import CandleReadPort
from mcp.technical_analysis.models import (
    AtrReport,
    BollingerReport,
    ConfirmationReport,
    DowReport,
    EmaReport,
    IndicatorReport,
    IntradayQuery,
    IntradaySetupEvaluation,
    IntradaySetupQuery,
    MultiTimeframeQuery,
    PatternReport,
    PostNewsLevelsQuery,
    RsiReport,
    SessionVwapQuery,
    SetupMetrics,
    SetupMetricsQuery,
    SwingReport,
    TimeframeQuery,
)

SERVER_NAME = "technical-analysis"

#: Timeframe de reference de l'ATR intraday. Le document ecrit « k x ATR(H1) »
#: partout ou une distance est normalisee : stops, tolerances de retest,
#: penetration d'un sweep. Le figer ici evite qu'un appelant ne change
#: l'echelle de toutes ces distances en changeant son timeframe d'analyse.
ATR_TIMEFRAME: Final[Timeframe] = Timeframe.H1

#: Profondeur de serie servant au seul calcul de l'ATR : assez pour couvrir le
#: warmup de l'indicateur, pas plus. Borne de cout, pas de regle metier.
ATR_LOOKBACK_CANDLES: Final[int] = 300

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
    _tool(
        "get_intraday_map",
        "Carte des niveaux du jour : PDH/PDL, range asiatique, extremes de session, "
        "VWAP, zones H4 heritees de la nuit et poches de liquidite.",
        IntradayQuery,
        IntradayMap,
    ),
    _tool(
        "get_asia_range",
        "Range asiatique 01h00-08h00 Paris. Non finalise avant 08h00, il n'est pas "
        "une base de cassure.",
        IntradayQuery,
        SessionRange,
    ),
    _tool(
        "get_session_vwap",
        "VWAP de la session en cours, ou son indisponibilite motivee. "
        "Le VWAP ne declenche jamais seul.",
        SessionVwapQuery,
        SessionVwap,
    ),
    _tool(
        "get_post_news_levels",
        "Niveaux laisses par une publication : extremes post-news, origine de "
        "l'impulsion et premier retest exploitable.",
        PostNewsLevelsQuery,
        PostNewsLevels,
    ),
    _tool(
        "evaluate_intraday_setup",
        "Presence de la geometrie d'un setup intraday. Rend un candidat ou un motif "
        "d'absence ; jamais un verdict de trade.",
        IntradaySetupQuery,
        IntradaySetupEvaluation,
    ),
)


def build_technical_analysis_server(
    candles_port: CandleReadPort,
    *,
    technical_config: TechnicalEngineConfig | None = None,
    zone_config: ZoneEngineConfig | None = None,
    trading_calendar: TradingCalendarService | None = None,
    intraday_config: IntradayEngineConfig = DEFAULT_INTRADAY_CONFIG,
    postnews_config: PostNewsEngineConfig = DEFAULT_POSTNEWS_CONFIG,
) -> MCPServer:
    """Assemble le serveur au-dessus des moteurs technique, zones et intraday.

    `trading_calendar` n'est pas un port : le service est pur, sans I/O et sans
    etat, donc il n'y a aucun privilege a restreindre par le typage. Il reste
    injectable pour qu'un rejeu fournisse la configuration de calendrier en
    vigueur a l'epoque rejouee.
    """
    technical = technical_config or TechnicalEngineConfig()
    zones_config = zone_config or ZoneEngineConfig()
    days = trading_calendar or TradingCalendarService()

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

    async def _intraday_atr(pair: Pair, as_of: datetime) -> Decimal | None:
        """ATR(H1) de reference, `None` si le warmup n'est pas couvert.

        `None` remonte tel quel jusqu'aux detecteurs, qui refusent de produire
        un candidat sans echelle : un stop dimensionne sur un ATR suppose
        serait pose au hasard.
        """
        candles = await _candles(pair, ATR_TIMEFRAME, as_of=as_of, limit=ATR_LOOKBACK_CANDLES)
        view = build_timeframe_technicals(
            candles, pair=pair, timeframe=ATR_TIMEFRAME, as_of=as_of, config=technical
        )
        return view.atr.value if view.atr is not None else None

    async def _overnight_zones(pair: Pair, as_of: datetime, count: int) -> list[Zone]:
        """Zones H4 vivantes a l'entree de la nuit, via le moteur de zones.

        Le serveur ne redefinit pas ce qu'est une zone : il reutilise la carte
        du moteur, pour que la carte intraday et `get_zones` ne puissent pas
        decrire deux marches differents.
        """
        series = await _series(pair, zones_config.zone_timeframes, as_of=as_of, limit=count)
        zone_map = build_zone_map(
            pair, as_of, series, config=zones_config, technical_config=technical
        )
        view = zone_map.timeframes.get(Timeframe.H4)
        return list(view.zones) if view is not None else []

    async def _intraday_map(args: IntradayQuery) -> IntradayMap:
        as_of = args.as_of or utc_now()
        trading_date = days.trading_day_id(as_of)
        series = await _candles(args.pair, args.timeframe, as_of=as_of, limit=args.count)
        zones = await _overnight_zones(args.pair, as_of, args.count)
        atr = await _intraday_atr(args.pair, as_of)

        built = build_intraday_map(
            pair=args.pair,
            trading_date=trading_date,
            trading_day_id=args.trading_day_id,
            at=as_of,
            calendar=days,
            config=intraday_config,
            intraday_candles=series,
            overnight_zones=zones,
            atr_value=atr,
        )
        if zones:
            return built
        # Le moteur ne peut pas signaler l'absence d'une entree qu'il n'a pas
        # recue : sans cet ajout, une carte sans zone H4 serait indiscernable
        # d'une nuit ou aucune zone n'a ete touchee.
        return built.model_copy(
            update={
                "warnings": (
                    *built.warnings,
                    "OVERNIGHT_ZONES_UNAVAILABLE : aucune zone H4 vivante a suivre cette nuit",
                )
            }
        )

    async def get_intraday_map(args: IntradayQuery) -> IntradayMap:
        return await _intraday_map(args)

    async def get_asia_range(args: IntradayQuery) -> SessionRange:
        as_of = args.as_of or utc_now()
        series = await _candles(args.pair, args.timeframe, as_of=as_of, limit=args.count)
        window = asia_range(
            series,
            pair=args.pair,
            trading_date=days.trading_day_id(as_of),
            trading_day_id=args.trading_day_id,
            calendar=days,
            at=as_of,
            atr_value=await _intraday_atr(args.pair, as_of),
        )
        if window is None:
            raise source_unavailable(
                f"range asiatique {args.pair}",
                reason="aucune bougie cloturee entre 01h00 et 08h00 sur cette journee",
            )
        return window

    async def get_session_vwap(args: SessionVwapQuery) -> SessionVwap:
        as_of = args.as_of or utc_now()
        series = await _candles(args.pair, args.timeframe, as_of=as_of, limit=args.count)
        return session_vwap(
            series,
            pair=args.pair,
            trading_date=days.trading_day_id(as_of),
            calendar=days,
            config=intraday_config,
            at=as_of,
        )

    async def get_post_news_levels(args: PostNewsLevelsQuery) -> PostNewsLevels:
        as_of = args.as_of or utc_now()
        series = await _candles(args.pair, args.timeframe, as_of=as_of, limit=args.count)
        levels = compute_post_news_levels(
            series,
            event_id=args.event_id,
            pair=args.pair,
            event_at=args.event_at,
            config=postnews_config,
        )
        if levels is None:
            raise source_unavailable(
                f"niveaux post-news {args.event_id} {args.pair}",
                reason=(
                    "fenetre d'observation trop peu fournie : des niveaux extrapoles "
                    "feraient attendre un retest a un prix sans signification"
                ),
            )
        return levels

    async def evaluate_intraday_setup(args: IntradaySetupQuery) -> IntradaySetupEvaluation:
        as_of = args.as_of or utc_now()
        trading_date = days.trading_day_id(as_of)
        warnings: list[str] = []
        if not args.events:
            # Le blackout est un hard gate : ne pas pouvoir le verifier doit se
            # voir, sinon un candidat produit en plein spike passerait pour un
            # candidat produit hors publication.
            warnings.append(
                "BLACKOUT_NOT_VERIFIED : aucun evenement fourni, la fenetre de "
                "silence n'a pas pu etre verifiee"
            )

        def outcome(
            candidate: IntradaySetupCandidate | None, reason: str | None
        ) -> IntradaySetupEvaluation:
            return IntradaySetupEvaluation(
                pair=args.pair,
                setup_type=args.setup_type,
                as_of=as_of,
                trading_date=trading_date,
                candidate=candidate,
                reason=reason,
                warnings=tuple(warnings),
            )

        atr = await _intraday_atr(args.pair, as_of)
        if atr is None or atr <= 0:
            return outcome(
                None, "ATR_UNAVAILABLE : aucune echelle de volatilite, aucun stop dimensionnable"
            )

        intraday_map = await _intraday_map(args)
        if args.setup_type is IntradaySetupType.INTRADAY_LEVEL_PULLBACK:
            candidate = await _detect_pullback(args, as_of=as_of, atr=atr, levels=intraday_map)
        elif intraday_map.asia_range is None:
            return outcome(
                None, "ASIA_RANGE_UNAVAILABLE : aucune bougie cloturee entre 01h00 et 08h00"
            )
        else:
            candidate = await _detect_asia_setup(
                args, as_of=as_of, atr=atr, asia=intraday_map.asia_range, levels=intraday_map
            )
        if candidate is None:
            return outcome(
                None,
                f"NO_SETUP : la geometrie {args.setup_type.value} n'est pas presente a cet instant",
            )
        return outcome(candidate, None)

    async def _detect_pullback(
        args: IntradaySetupQuery, *, as_of: datetime, atr: Decimal, levels: IntradayMap
    ) -> IntradaySetupCandidate | None:
        """Pullback sur niveau : le seul detecteur dont le sens est impose."""
        series = await _candles(args.pair, args.timeframe, as_of=as_of, limit=args.count)
        # `direction` est garanti non nul par le schema d'entree pour ce setup.
        direction = args.direction or Direction.LONG
        return detect_intraday_level_pullback(
            series,
            pair=args.pair,
            at=as_of,
            levels=levels.levels,
            direction=direction,
            atr_value=atr,
            calendar=days,
            config=intraday_config,
            driver_direction=args.driver_direction,
            events=_events(args.events),
            spread=args.spread,
            max_spread=args.max_spread,
            target=args.target,
            pools=levels.liquidity_pools,
        )

    async def _detect_asia_setup(
        args: IntradaySetupQuery,
        *,
        as_of: datetime,
        atr: Decimal,
        asia: SessionRange,
        levels: IntradayMap,
    ) -> IntradaySetupCandidate | None:
        """Les trois setups adosses au range asiatique."""
        series = await _candles(args.pair, args.timeframe, as_of=as_of, limit=args.count)
        detector = {
            IntradaySetupType.ASIA_RANGE_BREAKOUT_RETEST: detect_asia_range_breakout_retest,
            IntradaySetupType.SWEEP_RECLAIM: detect_sweep_reclaim,
            IntradaySetupType.ASIA_CONTINUATION: detect_asia_continuation,
        }[args.setup_type]
        return detector(
            series,
            pair=args.pair,
            at=as_of,
            asia=asia,
            atr_value=atr,
            calendar=days,
            config=intraday_config,
            driver_direction=args.driver_direction,
            events=_events(args.events),
            spread=args.spread,
            max_spread=args.max_spread,
            target=args.target,
            pools=levels.liquidity_pools,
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
        "get_intraday_map": get_intraday_map,
        "get_asia_range": get_asia_range,
        "get_session_vwap": get_session_vwap,
        "get_post_news_levels": get_post_news_levels,
        "evaluate_intraday_setup": evaluate_intraday_setup,
    }
    return MCPServer(SERVER_NAME, TOOLS, handlers)


def _events(declared: Sequence[ScheduledEventInput]) -> tuple[ScheduledEvent, ...]:
    """Traduction unique des evenements transmis par l'appelant."""
    return tuple(event.to_event() for event in declared)


def _reference_atr(zone_map: ZoneMap) -> Decimal | None:
    """ATR du timeframe le plus fin disponible dans la carte."""
    available = [view for view in zone_map.timeframes.values() if view.atr is not None]
    if not available:
        return None
    finest = min(available, key=lambda view: view.timeframe.duration)
    return finest.atr
