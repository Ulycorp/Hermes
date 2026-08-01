"""Risk MCP (MASTER section 8.5, PLAN section 72).

    « Ce MCP expose le Risk Engine mais ne permet jamais de modifier ses
      regles. » (MASTER section 8.5)
    « Hermes peut appeler evaluate_trade, mais aucun outil ne modifie les
      limites. » (PLAN section 72)

Trois garde-fous structurels, pas seulement documentaires :

1. le serveur ne recoit qu'un `RiskReadPort` : `set_kill_switch`,
   `order_placed`, `order_filled` et `position_closed` lui sont inaccessibles ;
2. aucun outil n'accepte de configuration : les plafonds de sheet section 58
   sont deja geles par validation cote moteur, et rien ici n'y touche ;
3. `evaluate_trade` rend le verdict **sans le jeton d'approbation**. Le jeton
   est un moyen d'ecrire chez le broker ; il va du Risk Engine a l'Execution
   Gateway (MASTER section 9) et n'a rien a faire dans le contexte d'un LLM.

`calculate_position_size` ne prend pas d'equity en argument : elle vient de
l'etat journalier (RISK-030). Un appelant ne peut pas gonfler une taille en
declarant un capital fictif.
"""

from decimal import Decimal

from pydantic import BaseModel

from domain.models import RiskState
from engines.risk import calculate_position_size as compute_size
from engines.risk.state import remaining_budget, remaining_budget_pct
from mcp.common import AccessLevel, Handler, MCPServer, Role, ToolError, ToolErrorCode, ToolSpec
from mcp.common.ports import RiskReadPort
from mcp.risk.models import (
    DailyRisk,
    EvaluateTradeQuery,
    MomentQuery,
    PortfolioRisk,
    RemainingBudget,
    RiskVerdict,
    SizingQuery,
    SizingResult,
    TradeSlots,
)

SERVER_NAME = "risk"

#: Lecture de l'etat de risque : decider, critiquer, surveiller.
_READERS: frozenset[Role] = frozenset(
    {
        Role.HERMES,
        Role.PORTFOLIO_AGENT,
        Role.REVIEW_AGENT,
        Role.POST_TRADE_AGENT,
        Role.WATCHER,
    }
)

#: `evaluate_trade` est reserve a Hermes (PLAN section 72). Un analyste qui
#: pourrait demander un verdict serait tente d'en faire une decision : le
#: decideur est unique (invariant 1).
_DECIDER: frozenset[Role] = frozenset({Role.HERMES})


def _tool(
    name: str,
    description: str,
    input_model: type[BaseModel],
    output_model: type[BaseModel],
    *,
    roles: frozenset[Role] = _READERS,
) -> ToolSpec:
    return ToolSpec(
        name=name,
        server=SERVER_NAME,
        description=description,
        access=AccessLevel.READ,
        input_model=input_model,
        output_model=output_model,
        allowed_roles=roles,
    )


TOOLS: tuple[ToolSpec, ...] = (
    _tool(
        "evaluate_trade",
        "Verdict du Risk Engine sur une proposition. Ne rend jamais le jeton d'approbation.",
        EvaluateTradeQuery,
        RiskVerdict,
        roles=_DECIDER,
    ),
    _tool(
        "calculate_position_size",
        "Taille de position pour un niveau de risque autorise, sur l'equity de reference du jour.",
        SizingQuery,
        SizingResult,
    ),
    _tool(
        "get_daily_risk",
        "Budget de risque de la journee et sa consommation.",
        MomentQuery,
        DailyRisk,
    ),
    _tool(
        "get_remaining_budget",
        "Budget encore engageable et capacite a ouvrir un nouveau trade.",
        MomentQuery,
        RemainingBudget,
    ),
    _tool(
        "get_portfolio_risk",
        "Risque agrege des positions ouvertes face au plafond de portefeuille.",
        MomentQuery,
        PortfolioRisk,
    ),
    _tool(
        "get_trade_slots",
        "Places restantes : nouveaux trades du jour et positions ouvertes.",
        MomentQuery,
        TradeSlots,
    ),
    _tool("get_risk_state", "Etat journalier complet du Risk Engine.", MomentQuery, RiskState),
)


def build_risk_server(risk_port: RiskReadPort) -> MCPServer:
    """Assemble le serveur au-dessus d'un port de lecture du Risk Engine."""
    config = risk_port.config

    async def evaluate_trade(args: EvaluateTradeQuery) -> RiskVerdict:
        evaluation = await risk_port.evaluate(
            args.proposal,
            portfolio=args.portfolio,
            instrument=args.instrument,
            now=args.now,
        )
        return RiskVerdict(
            # Le jeton est retire du verdict rendu a l'appelant.
            evaluation=evaluation.model_copy(update={"approval": None}),
            approval_issued=evaluation.approval is not None,
        )

    async def calculate_position_size(args: SizingQuery) -> SizingResult:
        if args.risk_pct not in config.allowed_risk_levels:
            levels = [str(level) for level in config.allowed_risk_levels]
            raise ToolError(
                ToolErrorCode.INVALID_ARGUMENTS,
                f"niveau de risque non autorise : {args.risk_pct} "
                f"(RISK-003, autorises : {', '.join(levels)})",
                details={"allowed_risk_levels": levels},
            )
        state = await risk_port.current_state(now=args.now)
        try:
            sizing = compute_size(
                equity=state.reference_equity,
                risk_pct=args.risk_pct,
                entry=args.entry,
                stop=args.stop,
                instrument=args.instrument,
                slippage_buffer_ratio=config.slippage_buffer_ratio,
            )
        except ValueError as exc:
            raise ToolError(ToolErrorCode.INVALID_ARGUMENTS, f"sizing impossible : {exc}") from exc
        return SizingResult(sizing=sizing, reference_equity=state.reference_equity)

    async def get_daily_risk(args: MomentQuery) -> DailyRisk:
        state = await risk_port.current_state(now=args.now)
        return DailyRisk(
            business_date=state.business_date,
            reference_equity=state.reference_equity,
            daily_risk_limit=state.daily_risk_limit,
            daily_risk_reserved=state.daily_risk_reserved,
            daily_realized_loss=state.daily_realized_loss,
            remaining=remaining_budget(state),
            remaining_pct=remaining_budget_pct(state),
            lock_state=state.lock_state.value,
        )

    async def get_remaining_budget(args: MomentQuery) -> RemainingBudget:
        state = await risk_port.current_state(now=args.now)
        remaining_pct = remaining_budget_pct(state)
        return RemainingBudget(
            remaining=remaining_budget(state),
            remaining_pct=remaining_pct,
            minimum_trade_risk_pct=config.trade_risk_min_pct,
            allows_new_trade=remaining_pct >= config.trade_risk_min_pct,
        )

    async def get_portfolio_risk(args: MomentQuery) -> PortfolioRisk:
        state = await risk_port.current_state(now=args.now)
        reserved_pct = sum(state.reservations.values(), Decimal(0))
        maximum = config.max_portfolio_risk_pct
        return PortfolioRisk(
            open_positions=state.open_positions,
            reserved_pct=reserved_pct,
            max_portfolio_risk_pct=maximum,
            within_limit=maximum is None or reserved_pct <= maximum,
        )

    async def get_trade_slots(args: MomentQuery) -> TradeSlots:
        state = await risk_port.current_state(now=args.now)
        return TradeSlots(
            new_trades_today=state.new_trades_today,
            max_new_trades_per_day=config.max_new_trades_per_day,
            new_trades_remaining=max(0, config.max_new_trades_per_day - state.new_trades_today),
            open_positions=state.open_positions,
            max_open_positions=config.max_open_positions,
            open_slots_remaining=max(0, config.max_open_positions - state.open_positions),
            lock_state=state.lock_state.value,
        )

    async def get_risk_state(args: MomentQuery) -> RiskState:
        return await risk_port.current_state(now=args.now)

    handlers: dict[str, Handler] = {
        "evaluate_trade": evaluate_trade,
        "calculate_position_size": calculate_position_size,
        "get_daily_risk": get_daily_risk,
        "get_remaining_budget": get_remaining_budget,
        "get_portfolio_risk": get_portfolio_risk,
        "get_trade_slots": get_trade_slots,
        "get_risk_state": get_risk_state,
    }
    return MCPServer(SERVER_NAME, TOOLS, handlers)
