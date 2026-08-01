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
declarant un capital fictif. Meme regle pour le regulateur statistique : la
serie de R nets vient du depot des trades clos, jamais de l'appelant, sinon
un echantillon choisi desserrerait la reduction de risque.

Les trois outils du day trading (journee logique, regulateur, controles de
session) suivent la meme discipline : ils **exposent** un etat deterministe et
ne rendent aucun verdict. Une liste de motifs vide n'est pas une autorisation
de trader — c'est l'absence de frein de session, et le budget, les verrous de
journee et le sizing restent entiers.
"""

from decimal import Decimal

from pydantic import BaseModel

from domain.clock import utc_now
from domain.models import RiskRegulatorState, RiskState
from engines.calendar import TradingCalendarService
from engines.risk import (
    SessionGateContext,
    evaluate_regulator,
    evaluate_session_gates,
)
from engines.risk import calculate_position_size as compute_size
from engines.risk.state import remaining_budget, remaining_budget_pct
from mcp.common import (
    AccessLevel,
    Handler,
    MCPServer,
    Role,
    ToolError,
    ToolErrorCode,
    ToolSpec,
    source_unavailable,
)
from mcp.common.ports import PerformanceReadPort, RiskReadPort, RoutineReadPort
from mcp.risk.models import (
    DailyRisk,
    EvaluateTradeQuery,
    MomentOnlyQuery,
    MomentQuery,
    PortfolioRisk,
    RegulatorQuery,
    RemainingBudget,
    RiskVerdict,
    SessionGateQuery,
    SessionGateReport,
    SizingQuery,
    SizingResult,
    TradeSlots,
    TradingDayState,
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
    _tool(
        "get_trading_day_state",
        "Journee logique, avancement de la routine et jalons horaires (entry lock, "
        "pre-flat, flat obligatoire).",
        MomentOnlyQuery,
        TradingDayState,
    ),
    _tool(
        "get_statistical_regulator",
        "Etat du regulateur statistique et multiplicateur de risque associe. "
        "Rien ne se conclut sous 30 trades.",
        RegulatorQuery,
        RiskRegulatorState,
    ),
    _tool(
        "evaluate_session_gate",
        "Verdict horaire du calendrier et freins de session. Une liste de motifs "
        "vide ne vaut pas autorisation de trader.",
        SessionGateQuery,
        SessionGateReport,
    ),
)


def build_risk_server(
    risk_port: RiskReadPort,
    *,
    routine_port: RoutineReadPort | None = None,
    performance_port: PerformanceReadPort | None = None,
    trading_calendar: TradingCalendarService | None = None,
) -> MCPServer:
    """Assemble le serveur au-dessus d'un port de lecture du Risk Engine.

    Les deux ports supplementaires sont optionnels et refusent proprement quand
    ils manquent : un deploiement qui ne les cable pas rend
    `SOURCE_UNAVAILABLE` sur les outils concernes, jamais une journee par
    defaut ni un regulateur repose sur un echantillon vide. Aucun des deux
    n'ouvre le moindre chemin d'ecriture — ils ne portent que des lectures.
    """
    config = risk_port.config
    days = trading_calendar or TradingCalendarService()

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

    async def get_trading_day_state(args: MomentOnlyQuery) -> TradingDayState:
        if routine_port is None:
            raise source_unavailable(
                "journee de trading",
                reason="aucun depot de journee n'est branche sur ce serveur",
            )
        at = args.at or utc_now()
        trading_date = days.trading_day_id(at)
        day = await routine_port.get_trading_day(trading_date)
        if day is None:
            # La journee est creee par le reset de 23h00. Son absence est un
            # fait a remonter, pas une journee a fabriquer : sans elle, aucun
            # compteur de risque ni aucune statistique n'a de rattachement.
            raise ToolError(
                ToolErrorCode.NOT_FOUND,
                f"aucune journee de trading ouverte pour le {trading_date}",
                details={"trading_date": trading_date.isoformat()},
            )

        routine = await routine_port.get_routine_state(trading_date)
        warnings: list[str] = []
        if routine is None:
            warnings.append("ROUTINE_STATE_MISSING : la journee existe sans machine de routine")
        boundary = days.next_boundary(at)
        flat = days.flat_deadline(trading_date)
        return TradingDayState(
            at=at,
            trading_day=day,
            routine=routine,
            phase=days.current_phase(at),
            entry_lock_at=days.entry_lock(trading_date),
            pre_flat_at=days.pre_flat(trading_date),
            flat_deadline_at=flat,
            seconds_to_flat=max(0, int((flat - at).total_seconds())),
            friday_rule_active=days.is_friday_rule_active(at),
            next_phase=boundary[0] if boundary is not None else None,
            next_boundary_at=boundary[1] if boundary is not None else None,
            warnings=tuple(warnings),
        )

    async def get_statistical_regulator(args: RegulatorQuery) -> RiskRegulatorState:
        if performance_port is None:
            raise source_unavailable(
                "historique des R nets",
                reason=(
                    "aucun depot de trades clos n'est branche ; un echantillon vide "
                    "serait lu comme « aucun trade », ce que personne n'a verifie"
                ),
            )
        at = args.at or utc_now()
        # La plus large des deux fenetres suffit : celle de 30 trades en est un
        # suffixe. Lire au-dela n'ajouterait rien au verdict.
        recent = await performance_port.recent_net_r(
            limit=config.regulator_stopped_sample, as_of=at
        )
        return evaluate_regulator(
            recent, trading_date=days.trading_day_id(at), at=at, config=config
        )

    async def evaluate_session_gate(args: SessionGateQuery) -> SessionGateReport:
        at = args.at or utc_now()
        gate = days.evaluate_entry_time(
            args.pair,
            at,
            events=tuple(event.to_event() for event in args.events),
            min_seconds_before_flat=config.min_seconds_before_flat,
        )
        context = SessionGateContext(
            gate=gate,
            liquidity_tier=args.liquidity_tier,
            morning_brief_id=args.morning_brief_id,
            watchlist_entry_id=args.watchlist_entry_id,
            conditional_plan_id=args.conditional_plan_id,
            critical_asian_event=args.critical_asian_event,
            background_veto=args.background_veto,
            triangulation=args.triangulation,
            regulator=args.regulator,
            min_seconds_before_entry_lock=config.min_seconds_before_entry_lock,
            min_seconds_before_flat=config.min_seconds_before_flat,
        )
        warnings: list[str] = []
        if not args.events:
            warnings.append(
                "BLACKOUT_NOT_VERIFIED : aucun evenement transmis, la fenetre de "
                "silence n'a pas pu etre verifiee"
            )
        if args.liquidity_tier is None:
            warnings.append("LIQUIDITY_TIER_UNKNOWN : tier absent, traite comme non tradable")
        return SessionGateReport(
            gate=gate,
            session_reasons=evaluate_session_gates(context),
            blackout_checked=bool(args.events),
            warnings=tuple(warnings),
        )

    handlers: dict[str, Handler] = {
        "evaluate_trade": evaluate_trade,
        "calculate_position_size": calculate_position_size,
        "get_daily_risk": get_daily_risk,
        "get_remaining_budget": get_remaining_budget,
        "get_portfolio_risk": get_portfolio_risk,
        "get_trade_slots": get_trade_slots,
        "get_risk_state": get_risk_state,
        "get_trading_day_state": get_trading_day_state,
        "get_statistical_regulator": get_statistical_regulator,
        "evaluate_session_gate": evaluate_session_gate,
    }
    return MCPServer(SERVER_NAME, TOOLS, handlers)
