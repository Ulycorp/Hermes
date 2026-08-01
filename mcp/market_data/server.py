"""Market Data MCP (MASTER section 8.1, PLAN section 68).

    « Aucune capacite d'execution. »

Six outils en lecture seule au-dessus du depot de bougies de la phase 2. Le
serveur ne detient qu'un `CandleRepository` : il n'a structurellement aucun
moyen d'ecrire ou d'atteindre le broker.

Deux honnetetes explicites :

- un « quote » est ici la cloture de la derniere bougie **cloturee**, pas un
  tick — le champ `source` et `staleness_seconds` le disent ;
- `get_spread` n'a **aucune source** : le systeme ne recoit ni bid ni ask.
  L'outil echoue en `SOURCE_UNAVAILABLE` plutot que de rendre une valeur
  inventee, qu'un LLM ne pourrait pas distinguer d'une vraie (backlog P6-004).
"""

from domain.clock import utc_now
from domain.enums import Timeframe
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
    HistoricalQuery,
    MarketStatus,
    MomentQuery,
    OhlcQuery,
    PairQuery,
    Quote,
    SessionInfo,
    Spread,
    SpreadQuery,
)

SERVER_NAME = "market-data"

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
)


def build_market_data_server(
    candles_port: CandleReadPort,
    *,
    calendar: MarketCalendarConfig = DEFAULT_CALENDAR,
    quote_timeframe: Timeframe = Timeframe.H1,
) -> MCPServer:
    """Assemble le serveur au-dessus d'un port de lecture de bougies."""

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

    handlers: dict[str, Handler] = {
        "get_quote": get_quote,
        "get_ohlc": get_ohlc,
        "get_spread": get_spread,
        "get_session": get_session,
        "get_historical_data": get_historical_data,
        "get_market_status": get_market_status,
    }
    return MCPServer(SERVER_NAME, TOOLS, handlers)
