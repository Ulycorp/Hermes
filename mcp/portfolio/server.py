"""Portfolio MCP (MASTER section 8.4, PLAN section 71).

Neuf outils en lecture seule sur l'etat **local** du portefeuille : positions,
ordres, exposition, PnL, etat journalier du Risk Engine.

Point important : ce serveur lit la verite **du systeme**, pas celle du
broker. Le Broker MCP lit la verite **du broker**. Les confondre reviendrait
a supprimer l'ecart que la reconciliation existe pour detecter (PLAN
section 65) — c'est pourquoi `get_positions` existe des deux cotes sans que
les noms soient fusionnes.

Aucune conversion de devise n'est inventee : le systeme ne detient pas de
taux de change. Un PnL latent est rendu dans la devise de cotation de sa
paire, et un total n'apparait que si toutes les positions la partagent.
"""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel

from domain.clock import utc_now
from domain.enums import Direction, Timeframe
from domain.models import Money, Pair, Position, Price, RiskState
from engines.portfolio import ExposureLeg, NotionalLeg, notional_exposure, relation_between
from mcp.common import AccessLevel, Handler, MCPServer, Role, ToolSpec
from mcp.common.ports import CandleReadPort, PositionReadPort, RiskReadPort
from mcp.portfolio.models import (
    CorrelationReport,
    CurrencyExposure,
    ExposureReport,
    MomentQuery,
    OrderList,
    OrderQuery,
    PortfolioSnapshot,
    PositionList,
    PositionQuery,
    PositionRelation,
    RealizedPnlReport,
    ThemeExposure,
    ThemeExposureReport,
    UnrealizedPnlReport,
    UnrealizedPosition,
)

SERVER_NAME = "portfolio"

#: L'etat du portefeuille sert a decider, a critiquer et a surveiller. Ni le
#: Fundamental Agent ni le Technical Agent n'en ont besoin : PLAN section 84
#: dit du second qu'« il appelle le MCP technique », rien de plus.
_READERS: frozenset[Role] = frozenset(
    {
        Role.HERMES,
        Role.PORTFOLIO_AGENT,
        Role.REVIEW_AGENT,
        Role.POST_TRADE_AGENT,
        Role.WATCHER,
    }
)

#: Methode d'agregation declaree dans chaque reponse.
EXPOSURE_METHOD = "NOTIONAL_AT_ENTRY"
CORRELATION_METHOD = "CURRENCY_OVERLAP_MVP"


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
        "get_positions",
        "Positions connues du systeme (vue locale, pas la verite broker).",
        PositionQuery,
        PositionList,
    ),
    _tool("get_orders", "Ordres connus du systeme.", OrderQuery, OrderList),
    _tool(
        "get_exposure_by_currency",
        "Exposition nette et brute par devise, agregee sur les positions ouvertes.",
        MomentQuery,
        ExposureReport,
    ),
    _tool(
        "get_theme_exposure",
        "Exposition par theme macro ; taxonomie configurable, vide par defaut.",
        MomentQuery,
        ThemeExposureReport,
    ),
    _tool(
        "get_correlations",
        "Proximite entre positions ouvertes par devises partagees (proxy MVP).",
        MomentQuery,
        CorrelationReport,
    ),
    _tool(
        "get_realized_pnl",
        "PnL realise des positions cloturees, par devise de compte.",
        MomentQuery,
        RealizedPnlReport,
    ),
    _tool(
        "get_unrealized_pnl",
        "PnL latent des positions ouvertes, en devise de cotation.",
        MomentQuery,
        UnrealizedPnlReport,
    ),
    _tool(
        "get_daily_state",
        "Etat journalier du Risk Engine : verrous, budget, compteurs.",
        MomentQuery,
        RiskState,
    ),
    _tool(
        "get_portfolio_snapshot",
        "Vue agregee : etat journalier, positions, ordres, exposition, PnL.",
        MomentQuery,
        PortfolioSnapshot,
    ),
)


def build_portfolio_server(
    positions_port: PositionReadPort,
    risk_port: RiskReadPort,
    *,
    candles_port: CandleReadPort | None = None,
    mark_timeframe: Timeframe = Timeframe.H1,
    theme_taxonomy: dict[str, tuple[str, ...]] | None = None,
) -> MCPServer:
    """Assemble le serveur au-dessus de l'etat local et du Risk Engine.

    `candles_port` est optionnel : sans lui, le PnL latent n'est pas
    calculable et le declare — il ne rend jamais zero par defaut.
    """
    themes = dict(theme_taxonomy or {})

    async def get_positions(args: PositionQuery) -> PositionList:
        positions = await positions_port.list_positions(include_closed=args.include_closed)
        return PositionList(as_of=utc_now(), positions=positions)

    async def get_orders(args: OrderQuery) -> OrderList:
        orders = await positions_port.list_orders(active_only=args.active_only)
        return OrderList(as_of=utc_now(), orders=orders)

    async def _open_positions() -> list[Position]:
        return await positions_port.list_positions(include_closed=False)

    async def get_exposure_by_currency(args: MomentQuery) -> ExposureReport:
        at = args.at or utc_now()
        positions = await _open_positions()
        legs, warnings = _notional_legs(positions)
        net = notional_exposure(legs)
        gross = {currency: abs(value) for currency, value in net.items()}
        return ExposureReport(
            as_of=at,
            method=EXPOSURE_METHOD,
            position_count=len(positions),
            exposures=[
                CurrencyExposure(currency=currency, net=net[currency], gross=gross[currency])
                for currency in sorted(net)
            ],
            warnings=warnings,
        )

    async def get_theme_exposure(args: MomentQuery) -> ThemeExposureReport:
        at = args.at or utc_now()
        positions = await _open_positions()
        legs, warnings = _notional_legs(positions)
        net = notional_exposure(legs)
        if not themes:
            warnings.append("THEME_TAXONOMY_NOT_CONFIGURED")
        return ThemeExposureReport(
            as_of=at,
            themes=[
                ThemeExposure(
                    theme=theme,
                    currencies=sorted(currencies),
                    net=sum((net.get(currency, Decimal(0)) for currency in currencies), Decimal(0)),
                )
                for theme, currencies in sorted(themes.items())
            ],
            warnings=warnings,
        )

    async def get_correlations(args: MomentQuery) -> CorrelationReport:
        at = args.at or utc_now()
        positions = await _open_positions()
        sized = [position for position in positions if position.quantity > 0]
        relations: list[PositionRelation] = []
        for index, left in enumerate(sized):
            for right in sized[index + 1 :]:
                left_leg = ExposureLeg(
                    pair=left.pair, direction=left.direction, weight=left.quantity
                )
                right_leg = ExposureLeg(
                    pair=right.pair, direction=right.direction, weight=right.quantity
                )
                relations.append(
                    PositionRelation(
                        left_pair=left.pair,
                        left_direction=left.direction,
                        right_pair=right.pair,
                        right_direction=right.direction,
                        shared_currencies=sorted(
                            set(left.pair.currencies) & set(right.pair.currencies)
                        ),
                        relation=relation_between(left_leg, right_leg),
                    )
                )
        warnings = [] if len(sized) == len(positions) else ["POSITIONS_WITHOUT_QUANTITY_IGNORED"]
        return CorrelationReport(
            as_of=at, method=CORRELATION_METHOD, relations=relations, warnings=warnings
        )

    async def get_realized_pnl(args: MomentQuery) -> RealizedPnlReport:
        at = args.at or utc_now()
        positions = await positions_port.list_positions(include_closed=True)
        closed = [
            position
            for position in positions
            if position.closed_at is not None and position.closed_at <= at
        ]
        totals: dict[str, Decimal] = {}
        for position in closed:
            if position.realized_pnl is None:
                continue
            currency = position.realized_pnl.currency
            totals[currency] = totals.get(currency, Decimal(0)) + position.realized_pnl.amount
        return RealizedPnlReport(
            as_of=at,
            closed_positions=len(closed),
            by_currency=[
                Money(amount=totals[currency], currency=currency) for currency in sorted(totals)
            ],
        )

    async def get_unrealized_pnl(args: MomentQuery) -> UnrealizedPnlReport:
        at = args.at or utc_now()
        positions = [p for p in await _open_positions() if p.filled_entry is not None]
        if candles_port is None:
            return UnrealizedPnlReport(as_of=at, warnings=["NO_PRICE_SOURCE_CONFIGURED"])

        lines: list[UnrealizedPosition] = []
        warnings: list[str] = []
        for position in positions:
            mark = await _mark(candles_port, position.pair, at=at, timeframe=mark_timeframe)
            entry = position.filled_entry
            if mark is None or entry is None:
                warnings.append(f"NO_MARK_PRICE:{position.pair}")
                continue
            price, mark_time = mark
            sign = Decimal(1) if position.direction is Direction.LONG else Decimal(-1)
            lines.append(
                UnrealizedPosition(
                    position_id=str(position.id),
                    pair=position.pair,
                    direction=position.direction,
                    quantity=position.quantity,
                    entry=entry,
                    mark=price,
                    mark_time=mark_time,
                    pnl_quote_currency=position.pair.quote,
                    pnl=sign * (price.value - entry.value) * position.quantity,
                )
            )

        currencies = {line.pnl_quote_currency for line in lines}
        total: Money | None = None
        if len(currencies) == 1:
            total = Money(
                amount=sum((line.pnl for line in lines), Decimal(0)), currency=currencies.pop()
            )
        elif len(currencies) > 1:
            warnings.append("MIXED_QUOTE_CURRENCIES")
        return UnrealizedPnlReport(as_of=at, positions=lines, total=total, warnings=warnings)

    async def get_daily_state(args: MomentQuery) -> RiskState:
        return await risk_port.current_state(now=args.at)

    async def get_portfolio_snapshot(args: MomentQuery) -> PortfolioSnapshot:
        at = args.at or utc_now()
        state: RiskState = await risk_port.current_state(now=at)
        moment = MomentQuery(at=at)
        return PortfolioSnapshot(
            as_of=at,
            daily_state=state,
            open_positions=await _open_positions(),
            active_orders=await positions_port.list_orders(active_only=True),
            exposure=await get_exposure_by_currency(moment),
            correlations=await get_correlations(moment),
            unrealized=await get_unrealized_pnl(moment),
            realized=await get_realized_pnl(moment),
        )

    handlers: dict[str, Handler] = {
        "get_positions": get_positions,
        "get_orders": get_orders,
        "get_exposure_by_currency": get_exposure_by_currency,
        "get_theme_exposure": get_theme_exposure,
        "get_correlations": get_correlations,
        "get_realized_pnl": get_realized_pnl,
        "get_unrealized_pnl": get_unrealized_pnl,
        "get_daily_state": get_daily_state,
        "get_portfolio_snapshot": get_portfolio_snapshot,
    }
    return MCPServer(SERVER_NAME, TOOLS, handlers)


def _notional_legs(positions: Sequence[Position]) -> tuple[list[NotionalLeg], list[str]]:
    """Jambes notionnelles exploitables, et la raison des exclusions."""
    legs: list[NotionalLeg] = []
    warnings: list[str] = []
    for position in positions:
        entry = position.filled_entry or position.requested_entry
        if entry is None or position.quantity <= 0:
            warnings.append(f"POSITION_WITHOUT_ENTRY_OR_SIZE:{position.id}")
            continue
        legs.append(
            NotionalLeg(
                pair=position.pair,
                direction=position.direction,
                quantity=position.quantity,
                price=entry.value,
            )
        )
    return legs, warnings


async def _mark(
    candles_port: CandleReadPort,
    pair: Pair,
    *,
    at: datetime,
    timeframe: Timeframe,
) -> tuple[Price, datetime] | None:
    """Dernier prix connu : cloture de la derniere bougie cloturee."""
    candles = await candles_port.fetch_latest(pair, timeframe, as_of=at, limit=1)
    if not candles:
        return None
    last = candles[-1]
    return last.close, last.close_time


__all__ = [
    "CORRELATION_METHOD",
    "EXPOSURE_METHOD",
    "SERVER_NAME",
    "TOOLS",
    "build_portfolio_server",
]
