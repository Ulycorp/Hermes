"""Market Data MCP (MASTER section 8.1, PLAN section 68).

    « Aucune capacite d'execution. »

Douze outils en lecture seule au-dessus du depot de bougies de la phase 2. Le
serveur ne detient qu'un `CandleRepository` : il n'a structurellement aucun
moyen d'ecrire ou d'atteindre le broker.

Trois honnetetes explicites :

- un « quote » est ici la cloture de la derniere bougie **cloturee**, pas un
  tick — le champ `source` et `staleness_seconds` le disent ;
- `get_spread` n'a **aucune source** : le systeme ne recoit ni bid ni ask.
  L'outil echoue en `SOURCE_UNAVAILABLE` plutot que de rendre une valeur
  inventee, qu'un LLM ne pourrait pas distinguer d'une vraie (backlog P6-004) ;
- `get_tick_volume` ne rend jamais un chiffre nu. Le spot Forex n'a pas de
  volume centralise : la mesure voyage avec sa qualite, faute de quoi un
  volume broker constant passerait pour une mesure de marche.

Les outils du day trading (niveaux de session, VWAP, jambes de croix, WTI,
CNH) delegent aux moteurs `intraday`, `fundamental` et au calendrier : le
serveur ne calcule rien lui-meme, pour que l'outil et le moteur ne puissent
pas diverger.
"""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Final

from domain.clock import utc_now
from domain.enums import DataQualityStatus, Direction, Timeframe
from domain.models import (
    Candle,
    ChinaContext,
    CommodityContext,
    CrossTriangulation,
    IntradayLevel,
    Pair,
    SessionVwap,
)
from engines.calendar import TradingCalendarService
from engines.fundamental import assess_china_context, assess_oil_context, legs_of, triangulate
from engines.intraday import (
    DEFAULT_INTRADAY_CONFIG,
    IntradayEngineConfig,
    previous_day_high_low,
    session_high_low,
    session_vwap,
)
from mcp.common import AccessLevel, Handler, MCPServer, Role, ToolSpec, source_unavailable
from mcp.common.ports import CandleReadPort
from mcp.market_data.calendar import (
    DEFAULT_CALENDAR,
    MarketCalendarConfig,
    active_sessions,
    is_open,
    liquidity_band,
    next_transition,
)
from mcp.market_data.models import (
    CandleWindow,
    ChinaQuery,
    CommodityQuery,
    CrossLegs,
    CrossLegsQuery,
    HistoricalQuery,
    LegObservation,
    MarketStatus,
    MomentQuery,
    OhlcQuery,
    PairQuery,
    Quote,
    SeriesQuery,
    SessionInfo,
    SessionLevels,
    Spread,
    SpreadQuery,
    TickVolumeReport,
)

SERVER_NAME = "market-data"

#: Instrument dont les bougies portent le brut de reference (section 6.9).
#: `Pair` sert ici d'identifiant d'instrument au sens du depot de bougies, pas
#: de paire de devises : c'est la seule cle que `CandleReadPort` accepte, et
#: ouvrir un second referentiel pour deux instruments couterait plus qu'il ne
#: clarifierait. L'instrument reste injectable, car son symbole depend du
#: broker.
OIL_INSTRUMENT: Final[Pair] = Pair("WTI_USD")

#: Yuan offshore (section 6.10). La convention de signe est celle du moteur :
#: une hausse de USD/CNH est un yuan plus faible, donc une pression sur le bloc
#: AUD/NZD.
CNH_INSTRUMENT: Final[Pair] = Pair("USD_CNH")

#: Toute analyse a besoin du prix ; l'Execution Gateway, non — il travaille
#: sur les reponses du broker (moindre privilege).
_READERS: frozenset[Role] = frozenset(
    {
        Role.HERMES,
        Role.FUNDAMENTAL_AGENT,
        Role.TECHNICAL_AGENT,
        Role.PORTFOLIO_AGENT,
        Role.REVIEW_AGENT,
        Role.POST_TRADE_AGENT,
        Role.WATCHER,
    }
)

TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="get_quote",
        server=SERVER_NAME,
        description=(
            "Prix de reference d'une paire, derive de la derniere bougie cloturee. "
            "Ce n'est pas un tick : consulter staleness_seconds."
        ),
        access=AccessLevel.READ,
        input_model=PairQuery,
        output_model=Quote,
        allowed_roles=_READERS,
    ),
    ToolSpec(
        name="get_ohlc",
        server=SERVER_NAME,
        description="Dernieres bougies cloturees d'une paire et d'un timeframe.",
        access=AccessLevel.READ,
        input_model=OhlcQuery,
        output_model=CandleWindow,
        allowed_roles=_READERS,
    ),
    ToolSpec(
        name="get_spread",
        server=SERVER_NAME,
        description="Ecart bid/ask courant. Aucune source de cotation n'est branchee.",
        access=AccessLevel.READ,
        input_model=SpreadQuery,
        output_model=Spread,
        allowed_roles=_READERS,
    ),
    ToolSpec(
        name="get_session",
        server=SERVER_NAME,
        description="Sessions Forex actives et liquidite indicative a un instant donne.",
        access=AccessLevel.READ,
        input_model=MomentQuery,
        output_model=SessionInfo,
        allowed_roles=_READERS,
    ),
    ToolSpec(
        name="get_historical_data",
        server=SERVER_NAME,
        description="Bougies cloturees sur un intervalle [start, end).",
        access=AccessLevel.READ,
        input_model=HistoricalQuery,
        output_model=CandleWindow,
        allowed_roles=_READERS,
    ),
    ToolSpec(
        name="get_market_status",
        server=SERVER_NAME,
        description="Marche ouvert ou ferme, et prochain basculement.",
        access=AccessLevel.READ,
        input_model=MomentQuery,
        output_model=MarketStatus,
        allowed_roles=_READERS,
    ),
    ToolSpec(
        name="get_session_levels",
        server=SERVER_NAME,
        description=(
            "PDH, PDL et extremes de la session en cours. Un niveau non calculable "
            "est absent et explique, jamais remplace."
        ),
        access=AccessLevel.READ,
        input_model=SeriesQuery,
        output_model=SessionLevels,
        allowed_roles=_READERS,
    ),
    ToolSpec(
        name="get_tick_volume",
        server=SERVER_NAME,
        description=(
            "Volume broker d'une serie et sa qualite. Le spot Forex n'a pas de volume "
            "centralise : la mesure ne va jamais sans son degre de confiance."
        ),
        access=AccessLevel.READ,
        input_model=SeriesQuery,
        output_model=TickVolumeReport,
        allowed_roles=_READERS,
    ),
    ToolSpec(
        name="get_session_vwap",
        server=SERVER_NAME,
        description=(
            "VWAP de la session en cours, ou son indisponibilite motivee. "
            "Le VWAP ne declenche jamais seul."
        ),
        access=AccessLevel.READ,
        input_model=SeriesQuery,
        output_model=SessionVwap,
        allowed_roles=_READERS,
    ),
    ToolSpec(
        name="get_cross_legs",
        server=SERVER_NAME,
        description=(
            "Jambes en dollar d'une croix et leur sens observe ; verdict mecanique "
            "de triangulation si la direction de la croix est fournie."
        ),
        access=AccessLevel.READ,
        input_model=CrossLegsQuery,
        output_model=CrossLegs,
        allowed_roles=_READERS,
    ),
    ToolSpec(
        name="get_wti_context",
        server=SERVER_NAME,
        description=(
            "Contexte petrole : variation du WTI et effet potentiel sur le CAD. "
            "Le WTI ne declenche jamais seul une position."
        ),
        access=AccessLevel.READ,
        input_model=CommodityQuery,
        output_model=CommodityContext,
        allowed_roles=_READERS,
    ),
    ToolSpec(
        name="get_cnh_context",
        server=SERVER_NAME,
        description=(
            "Contexte Chine pour AUD et NZD : variation de USD/CNH, plus PMI et "
            "sentiment si l'appelant les connait. Aucune source n'est devinee."
        ),
        access=AccessLevel.READ,
        input_model=ChinaQuery,
        output_model=ChinaContext,
        allowed_roles=_READERS,
    ),
)


def build_market_data_server(
    candles_port: CandleReadPort,
    *,
    calendar: MarketCalendarConfig = DEFAULT_CALENDAR,
    quote_timeframe: Timeframe = Timeframe.H1,
    trading_calendar: TradingCalendarService | None = None,
    intraday_config: IntradayEngineConfig = DEFAULT_INTRADAY_CONFIG,
    oil_instrument: Pair = OIL_INSTRUMENT,
    cnh_instrument: Pair = CNH_INSTRUMENT,
) -> MCPServer:
    """Assemble le serveur au-dessus d'un port de lecture de bougies.

    `trading_calendar` n'est pas un port : le service est pur, sans I/O et sans
    etat, donc il n'y a aucun privilege a restreindre. Il est injectable pour
    qu'un rejeu puisse fournir la configuration de calendrier de l'epoque.
    """
    days = trading_calendar or TradingCalendarService()

    async def get_quote(args: PairQuery) -> Quote:
        as_of = args.as_of or utc_now()
        candles = await candles_port.fetch_latest(args.pair, quote_timeframe, as_of=as_of, limit=1)
        if not candles:
            raise source_unavailable(
                f"quote {args.pair} {quote_timeframe.value}",
                reason="aucune bougie cloturee disponible a cet instant",
            )
        last = candles[-1]
        return Quote(
            pair=args.pair,
            mid=last.close,
            timeframe=quote_timeframe,
            as_of=as_of,
            candle_close_time=last.close_time,
            source=last.source or "market_candles",
            staleness_seconds=max(0, int((as_of - last.close_time).total_seconds())),
        )

    async def get_ohlc(args: OhlcQuery) -> CandleWindow:
        as_of = args.as_of or utc_now()
        candles = await candles_port.fetch_latest(
            args.pair, args.timeframe, as_of=as_of, limit=args.count
        )
        return CandleWindow(
            pair=args.pair,
            timeframe=args.timeframe,
            as_of=as_of,
            candles=candles,
            truncated=len(candles) >= args.count,
        )

    async def get_spread(args: SpreadQuery) -> Spread:
        raise source_unavailable(
            f"spread {args.pair}",
            reason=(
                "aucun flux de cotation bid/ask n'est branche ; le connecteur "
                "broker reel attend l'audit de la phase 0 (P0-004)"
            ),
        )

    async def get_session(args: MomentQuery) -> SessionInfo:
        at = args.at or utc_now()
        return SessionInfo(
            at=at,
            market_open=is_open(at, config=calendar),
            active_sessions=list(active_sessions(at, config=calendar)),
            liquidity_band=liquidity_band(at, config=calendar),
            dst_aware=calendar.dst_aware,
        )

    async def get_historical_data(args: HistoricalQuery) -> CandleWindow:
        if args.end <= args.start:
            raise source_unavailable(
                f"historique {args.pair}",
                reason="intervalle vide : end doit etre strictement posterieur a start",
            )
        candles = await candles_port.fetch_latest(
            args.pair, args.timeframe, as_of=args.end, limit=args.max_candles
        )
        window = [candle for candle in candles if candle.open_time >= args.start]
        return CandleWindow(
            pair=args.pair,
            timeframe=args.timeframe,
            as_of=args.end,
            candles=window,
            # Le depot a rendu son plafond : des bougies plus anciennes
            # existent peut-etre. La troncature est declaree, jamais muette.
            truncated=len(candles) >= args.max_candles and len(window) == len(candles),
        )

    async def get_market_status(args: MomentQuery) -> MarketStatus:
        at = args.at or utc_now()
        open_now = is_open(at, config=calendar)
        transition = next_transition(at, config=calendar)
        return MarketStatus(
            at=at,
            is_open=open_now,
            next_open=None if open_now else transition,
            next_close=transition if open_now else None,
            reason="MARKET_OPEN" if open_now else "MARKET_CLOSED",
        )

    async def get_session_levels(args: SeriesQuery) -> SessionLevels:
        as_of = args.as_of or utc_now()
        series = await candles_port.fetch_latest(
            args.pair, args.timeframe, as_of=as_of, limit=args.count
        )
        trading_date = days.trading_day_id(as_of)
        levels: list[IntradayLevel] = []
        warnings: list[str] = []

        previous_day = previous_day_high_low(
            series, pair=args.pair, trading_date=trading_date, calendar=days, at=as_of
        )
        if previous_day is None:
            warnings.append(
                "PDH_PDL_UNAVAILABLE : aucune bougie cloturee sur la journee ouvree precedente"
            )
        else:
            levels.extend(previous_day)

        current = session_high_low(series, pair=args.pair, at=as_of, calendar=days)
        if current is None:
            warnings.append("SESSION_EXTREMES_UNAVAILABLE : aucune bougie sur la session en cours")
        else:
            levels.extend(current)

        return SessionLevels(
            pair=args.pair,
            as_of=as_of,
            trading_date=trading_date,
            session=days.current_session(as_of),
            levels=tuple(levels),
            warnings=tuple(warnings),
        )

    async def get_tick_volume(args: SeriesQuery) -> TickVolumeReport:
        as_of = args.as_of or utc_now()
        series = await candles_port.fetch_latest(
            args.pair, args.timeframe, as_of=as_of, limit=args.count
        )
        volumes = [candle.volume for candle in series if candle.volume is not None]
        distinct = len(set(volumes))
        reason = _volume_defect(len(series), volumes, distinct, config=intraday_config)
        usable = reason is None
        return TickVolumeReport(
            pair=args.pair,
            timeframe=args.timeframe,
            as_of=as_of,
            candle_count=len(series),
            samples=len(volumes),
            missing=len(series) - len(volumes),
            distinct_values=distinct,
            # Une somme partielle serait lue comme une mesure : hors du cas
            # `FRESH`, aucun chiffre n'est rendu.
            total=sum(volumes, Decimal(0)) if usable else None,
            average=(sum(volumes, Decimal(0)) / len(volumes)) if usable else None,
            status=DataQualityStatus.FRESH if usable else DataQualityStatus.MISSING,
            reason=reason,
        )

    async def get_session_vwap(args: SeriesQuery) -> SessionVwap:
        as_of = args.as_of or utc_now()
        series = await candles_port.fetch_latest(
            args.pair, args.timeframe, as_of=as_of, limit=args.count
        )
        return session_vwap(
            series,
            pair=args.pair,
            trading_date=days.trading_day_id(as_of),
            calendar=days,
            config=intraday_config,
            at=as_of,
        )

    async def _observe(
        pair: Pair, *, timeframe: Timeframe, count: int, as_of: datetime
    ) -> LegObservation:
        """Sens et amplitude du mouvement d'une paire sur la fenetre demandee.

        `direction` reste `None` sur un mouvement exactement nul ou une serie
        trop courte : la triangulation lit cette absence comme « jambe non
        observee » et refuse de conclure, au lieu de compter une confirmation.
        """
        series = await candles_port.fetch_latest(pair, timeframe, as_of=as_of, limit=count)
        if len(series) < 2:
            return LegObservation(pair=pair, candle_count=len(series))
        reference = series[0].open
        last = series[-1].close
        change = last.value - reference.value
        return LegObservation(
            pair=pair,
            reference=reference,
            last=last,
            change=change,
            direction=_direction_of(change),
            candle_count=len(series),
        )

    async def get_cross_legs(args: CrossLegsQuery) -> CrossLegs:
        as_of = args.as_of or utc_now()
        legs = legs_of(args.pair)
        if legs is None:
            return CrossLegs(
                pair=args.pair,
                as_of=as_of,
                timeframe=args.timeframe,
                applicable=False,
                warnings=(
                    "TRIANGULATION_NOT_APPLICABLE : paire en dollar ou devise hors "
                    "hierarchie de cotation connue",
                ),
            )

        cross = await _observe(args.pair, timeframe=args.timeframe, count=args.count, as_of=as_of)
        leg_a = await _observe(legs[0], timeframe=args.timeframe, count=args.count, as_of=as_of)
        leg_b = await _observe(legs[1], timeframe=args.timeframe, count=args.count, as_of=as_of)

        warnings = tuple(
            f"LEG_DIRECTION_UNKNOWN : {leg.pair} sans sens observe sur la fenetre"
            for leg in (leg_a, leg_b)
            if leg.direction is None
        )
        triangulation: CrossTriangulation | None = None
        if args.cross_direction is not None:
            triangulation = triangulate(
                args.pair, args.cross_direction, leg_a.direction, leg_b.direction
            )
        return CrossLegs(
            pair=args.pair,
            as_of=as_of,
            timeframe=args.timeframe,
            applicable=True,
            cross=cross,
            leg_a=leg_a,
            leg_b=leg_b,
            triangulation=triangulation,
            warnings=warnings,
        )

    async def get_wti_context(args: CommodityQuery) -> CommodityContext:
        as_of = args.as_of or utc_now()
        series = await candles_port.fetch_latest(
            oil_instrument, args.timeframe, as_of=as_of, limit=args.count
        )
        # `None` traverse le moteur jusqu'a l'evidence `SOURCE_UNAVAILABLE` :
        # aucun contexte ne sera bati sur une variation supposee nulle.
        return assess_oil_context(_change_pct(series))

    async def get_cnh_context(args: ChinaQuery) -> ChinaContext:
        as_of = args.as_of or utc_now()
        series = await candles_port.fetch_latest(
            cnh_instrument, args.timeframe, as_of=as_of, limit=args.count
        )
        return assess_china_context(
            cnh_change_pct=_change_pct(series),
            china_pmi=args.china_pmi,
            asian_sentiment=args.asian_sentiment,
        )

    handlers: dict[str, Handler] = {
        "get_quote": get_quote,
        "get_ohlc": get_ohlc,
        "get_spread": get_spread,
        "get_session": get_session,
        "get_historical_data": get_historical_data,
        "get_market_status": get_market_status,
        "get_session_levels": get_session_levels,
        "get_tick_volume": get_tick_volume,
        "get_session_vwap": get_session_vwap,
        "get_cross_legs": get_cross_legs,
        "get_wti_context": get_wti_context,
        "get_cnh_context": get_cnh_context,
    }
    return MCPServer(SERVER_NAME, TOOLS, handlers)


def _direction_of(change: Decimal) -> Direction | None:
    """Sens d'un mouvement ; `None` quand il n'y en a pas."""
    if change > 0:
        return Direction.LONG
    if change < 0:
        return Direction.SHORT
    return None


def _change_pct(candles: Sequence[Candle]) -> Decimal | None:
    """Variation en pourcentage sur la fenetre, `None` si non mesurable.

    Deux bougies au minimum : une seule ne dit rien d'une variation, et rendre
    zero affirmerait une stabilite jamais observee.
    """
    if len(candles) < 2:
        return None
    reference = candles[0].open.value
    if reference <= 0:
        return None
    return (candles[-1].close.value - reference) / reference * Decimal(100)


def _volume_defect(
    candle_count: int,
    volumes: Sequence[Decimal],
    distinct: int,
    *,
    config: IntradayEngineConfig,
) -> str | None:
    """Motif rendant le volume inexploitable, `None` s'il est utilisable.

    Les seuils sont ceux du VWAP (`vwap_min_samples`,
    `vwap_min_distinct_volumes`) : un volume juge inexploitable par cet outil
    doit l'etre aussi par le calcul qui s'en sert, sinon les deux se
    contrediraient sur la meme serie.
    """
    if candle_count == 0:
        return "aucune bougie cloturee sur la fenetre"
    if len(volumes) < candle_count:
        return f"volume absent sur {candle_count - len(volumes)} bougie(s)"
    if sum(volumes, Decimal(0)) <= 0:
        return "volume total nul : mesure sans signification"
    if distinct < config.vwap_min_distinct_volumes:
        return "volume constant : source synthetique, mesure sans signification"
    if len(volumes) < config.vwap_min_samples:
        return f"echantillon insuffisant : {len(volumes)} < {config.vwap_min_samples}"
    return None
