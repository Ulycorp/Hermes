"""Portfolio MCP et Risk MCP (MASTER sections 8.4 et 8.5)."""

from datetime import timedelta
from decimal import Decimal

import pytest

from domain.enums import Direction, RiskLockState
from domain.models import Pair
from engines.portfolio import ExposureRelation
from mcp.common import Role, ToolError, ToolErrorCode
from mcp.portfolio import CORRELATION_METHOD, EXPOSURE_METHOD
from tests.fixtures.mcp import INSTRUMENT, NOW, build_harness, make_position

D = Decimal

PROPOSAL = {
    "pair": "EUR_USD",
    "direction": "LONG",
    "entry": "1.0820",
    "stop": "1.0770",
    "target": "1.0920",
    "quality_score": 95,
    "strategy_versions": {"fundamental": "1.0.0", "technical": "1.0.0", "risk": "1.0.0"},
}


class TestPortfolioReads:
    async def test_positions_come_from_the_local_store(self) -> None:
        harness = await build_harness()
        await harness.executions.insert_position(make_position())

        result = await harness.server("portfolio").call_tool(
            "get_positions", {}, role=Role.PORTFOLIO_AGENT
        )

        assert len(result.positions) == 1
        assert result.positions[0].pair == Pair("EUR_USD")

    async def test_closed_positions_are_excluded_by_default(self) -> None:
        harness = await build_harness()
        await harness.executions.insert_position(make_position(closed=True, realized=D(500)))

        default = await harness.server("portfolio").call_tool("get_positions", {}, role=Role.HERMES)
        with_closed = await harness.server("portfolio").call_tool(
            "get_positions", {"include_closed": True}, role=Role.HERMES
        )

        assert default.positions == []
        assert len(with_closed.positions) == 1


class TestExposure:
    async def test_exposure_declares_its_method(self) -> None:
        """Notionnel au prix d'entree : ce n'est pas le risque encouru."""
        harness = await build_harness()
        await harness.executions.insert_position(make_position(entry="1.0800"))

        report = await harness.server("portfolio").call_tool(
            "get_exposure_by_currency", {"at": NOW.isoformat()}, role=Role.PORTFOLIO_AGENT
        )

        assert report.method == EXPOSURE_METHOD
        by_currency = {item.currency: item.net for item in report.exposures}
        assert by_currency["EUR"] == D(100000)
        assert by_currency["USD"] == D(-108000)

    async def test_a_position_without_entry_is_reported_not_ignored(self) -> None:
        harness = await build_harness()
        position = make_position().model_copy(
            update={"filled_entry": None, "requested_entry": None}
        )
        await harness.executions.insert_position(position)

        report = await harness.server("portfolio").call_tool(
            "get_exposure_by_currency", {}, role=Role.HERMES
        )

        assert report.exposures == []
        assert len(report.warnings) == 1
        assert report.warnings[0].startswith("POSITION_WITHOUT_ENTRY")

    async def test_theme_exposure_admits_it_has_no_taxonomy(self) -> None:
        """Aucun document ne definit les themes : le dire vaut mieux qu'en inventer."""
        harness = await build_harness()
        await harness.executions.insert_position(make_position())

        report = await harness.server("portfolio").call_tool(
            "get_theme_exposure", {}, role=Role.HERMES
        )

        assert report.themes == []
        assert "THEME_TAXONOMY_NOT_CONFIGURED" in report.warnings

    async def test_a_configured_taxonomy_is_honoured(self) -> None:
        harness = await build_harness(theme_taxonomy={"DOLLAR_BLOC": ("USD",)})
        await harness.executions.insert_position(make_position(entry="1.0800"))

        report = await harness.server("portfolio").call_tool(
            "get_theme_exposure", {}, role=Role.HERMES
        )

        assert [theme.theme for theme in report.themes] == ["DOLLAR_BLOC"]
        assert report.themes[0].net == D(-108000)
        assert "THEME_TAXONOMY_NOT_CONFIGURED" not in report.warnings


class TestCorrelations:
    async def test_the_mvp_proxy_is_declared_as_such(self) -> None:
        harness = await build_harness()
        await harness.executions.insert_position(make_position(pair=Pair("EUR_USD")))
        await harness.executions.insert_position(make_position(pair=Pair("GBP_USD")))

        report = await harness.server("portfolio").call_tool(
            "get_correlations", {}, role=Role.PORTFOLIO_AGENT
        )

        assert report.method == CORRELATION_METHOD
        assert len(report.relations) == 1
        assert report.relations[0].relation is ExposureRelation.REINFORCING
        assert report.relations[0].shared_currencies == ["USD"]

    async def test_a_single_position_has_no_relation(self) -> None:
        harness = await build_harness()
        await harness.executions.insert_position(make_position())

        report = await harness.server("portfolio").call_tool(
            "get_correlations", {}, role=Role.HERMES
        )

        assert report.relations == []


class TestPnl:
    async def test_realized_pnl_is_grouped_by_currency(self) -> None:
        harness = await build_harness()
        await harness.executions.insert_position(make_position(closed=True, realized=D(500)))
        await harness.executions.insert_position(
            make_position(pair=Pair("GBP_USD"), closed=True, realized=D(-200))
        )

        report = await harness.server("portfolio").call_tool(
            "get_realized_pnl", {"at": NOW.isoformat()}, role=Role.POST_TRADE_AGENT
        )

        assert report.closed_positions == 2
        assert [money.amount for money in report.by_currency] == [D(300)]
        assert report.by_currency[0].currency == "EUR"

    async def test_unrealized_pnl_stays_in_the_quote_currency(self) -> None:
        """Sans taux de change, convertir vers la devise de compte serait inventer."""
        harness = await build_harness()
        await harness.executions.insert_position(make_position(entry="1.0800"))

        report = await harness.server("portfolio").call_tool(
            "get_unrealized_pnl", {"at": NOW.isoformat()}, role=Role.HERMES
        )

        assert len(report.positions) == 1
        line = report.positions[0]
        assert line.pnl_quote_currency == "USD"
        assert line.pnl == (line.mark.value - line.entry.value) * line.quantity
        assert report.total is not None
        assert report.total.currency == "USD"

    async def test_mixed_quote_currencies_prevent_a_total(self) -> None:
        harness = await build_harness(pairs=(Pair("EUR_USD"), Pair("EUR_GBP")))
        await harness.executions.insert_position(make_position(pair=Pair("EUR_USD")))
        await harness.executions.insert_position(
            make_position(pair=Pair("EUR_GBP"), entry="0.8500")
        )

        report = await harness.server("portfolio").call_tool(
            "get_unrealized_pnl", {"at": NOW.isoformat()}, role=Role.HERMES
        )

        assert report.total is None
        assert "MIXED_QUOTE_CURRENCIES" in report.warnings

    async def test_without_a_price_source_the_tool_says_so(self) -> None:
        from infrastructure.execution import InMemoryExecutionRepository
        from mcp.portfolio import build_portfolio_server

        harness = await build_harness()
        server = build_portfolio_server(InMemoryExecutionRepository(), harness.risk)

        report = await server.call_tool("get_unrealized_pnl", {}, role=Role.HERMES)

        assert report.positions == []
        assert report.warnings == ["NO_PRICE_SOURCE_CONFIGURED"]


class TestSnapshot:
    async def test_the_snapshot_aggregates_every_view(self) -> None:
        harness = await build_harness()
        await harness.executions.insert_position(make_position())

        snapshot = await harness.server("portfolio").call_tool(
            "get_portfolio_snapshot", {"at": NOW.isoformat()}, role=Role.HERMES
        )

        assert snapshot.daily_state.lock_state is RiskLockState.ACTIVE
        assert len(snapshot.open_positions) == 1
        assert snapshot.exposure.method == EXPOSURE_METHOD
        assert snapshot.correlations.method == CORRELATION_METHOD


#: 14:00 UTC = 16h00 Paris : phase `LONDON_NY_OVERLAP`, fenetre EUR/USD
#: ouverte. `NOW` (13:00 UTC = 15h00 Paris) tombe dans la phase
#: `US_NEWS_BLACKOUT`, ou le Risk Engine refuse desormais toute entree — ce
#: qui est le comportement voulu, et qu'un test dedie verifie plus bas.
TRADABLE_NOW = NOW + timedelta(hours=1)


class TestRiskTools:
    async def test_the_verdict_never_carries_the_approval_token(self) -> None:
        """MASTER section 9 : le jeton va du Risk Engine au Gateway, pas a un LLM."""
        harness = await build_harness()

        verdict = await harness.server("risk").call_tool(
            "evaluate_trade",
            {
                "proposal": PROPOSAL,
                "instrument": INSTRUMENT.model_dump(mode="json"),
                "now": TRADABLE_NOW.isoformat(),
            },
            role=Role.HERMES,
        )

        assert verdict.evaluation.approved is True
        assert verdict.approval_issued is True
        assert verdict.evaluation.approval is None

    async def test_sizing_uses_the_reference_equity_not_the_caller(self) -> None:
        """RISK-030 : personne ne declare son capital pour agrandir sa position."""
        harness = await build_harness()

        result = await harness.server("risk").call_tool(
            "calculate_position_size",
            {
                "risk_pct": "1.0",
                "entry": "1.0820",
                "stop": "1.0770",
                "instrument": INSTRUMENT.model_dump(mode="json"),
                "now": NOW.isoformat(),
            },
            role=Role.PORTFOLIO_AGENT,
        )

        assert result.reference_equity.amount == D(100000)
        assert result.sizing.risk_amount.amount == D(1000)
        assert "equity" not in {field for field in result.model_fields_set if field == "equity"}

    @pytest.mark.parametrize("risk_pct", ["0.6", "1.5", "2.0"])
    async def test_an_unauthorised_risk_level_is_refused(self, risk_pct: str) -> None:
        """RISK-003 : 0,5 / 0,75 / 1,0 uniquement, aucune valeur intermediaire."""
        harness = await build_harness()

        with pytest.raises(ToolError) as error:
            await harness.server("risk").call_tool(
                "calculate_position_size",
                {
                    "risk_pct": risk_pct,
                    "entry": "1.0820",
                    "stop": "1.0770",
                    "instrument": INSTRUMENT.model_dump(mode="json"),
                },
                role=Role.HERMES,
            )

        assert error.value.code is ToolErrorCode.INVALID_ARGUMENTS
        assert "RISK-003" in error.value.message

    async def test_the_daily_budget_matches_the_two_percent_rule(self) -> None:
        harness = await build_harness()

        daily = await harness.server("risk").call_tool(
            "get_daily_risk", {"now": NOW.isoformat()}, role=Role.HERMES
        )

        assert daily.daily_risk_limit.amount == D(2000)
        assert daily.remaining.amount == D(2000)
        assert daily.remaining_pct == D(2)

    async def test_trade_slots_expose_the_hard_caps(self) -> None:
        harness = await build_harness()

        slots = await harness.server("risk").call_tool(
            "get_trade_slots", {"now": NOW.isoformat()}, role=Role.WATCHER
        )

        assert slots.max_new_trades_per_day == 2
        assert slots.max_open_positions == 3
        assert slots.new_trades_remaining == 2

    async def test_remaining_budget_says_whether_a_trade_still_fits(self) -> None:
        harness = await build_harness()
        await harness.risk.order_placed(order_id="a", risk_pct=D("1.0"), now=NOW)
        await harness.risk.order_placed(order_id="b", risk_pct=D("0.75"), now=NOW)

        budget = await harness.server("risk").call_tool(
            "get_remaining_budget", {"now": NOW.isoformat()}, role=Role.HERMES
        )

        assert budget.remaining_pct == D("0.25")
        assert budget.minimum_trade_risk_pct == D("0.5")
        # Budget restant sous 0,5 % : plus aucun trade, meme avec des places.
        assert budget.allows_new_trade is False

    async def test_no_tool_can_change_a_limit(self) -> None:
        """MASTER section 8.5 : le MCP expose le Risk Engine, il ne le modifie pas."""
        from mcp.catalogue import CATALOGUE
        from mcp.common import AccessLevel

        risk_tools = CATALOGUE.for_server("risk")

        assert all(spec.access is AccessLevel.READ for spec in risk_tools)
        forbidden = {"set_kill_switch", "order_placed", "order_filled", "position_closed"}
        assert {spec.name for spec in risk_tools} & forbidden == set()

    async def test_the_kill_switch_is_visible_but_not_actionable(self) -> None:
        harness = await build_harness()
        await harness.risk.set_kill_switch(engaged=True, reason="incident", now=NOW)

        state = await harness.server("risk").call_tool(
            "get_risk_state", {"now": NOW.isoformat()}, role=Role.HERMES
        )

        assert state.lock_state is RiskLockState.KILL_SWITCH
        with pytest.raises(ToolError) as error:
            await harness.server("risk").call_tool("set_kill_switch", {}, role=Role.HERMES)
        assert error.value.code is ToolErrorCode.UNKNOWN_TOOL

    async def test_a_rejected_proposal_reports_its_rule_ids(self) -> None:
        harness = await build_harness()
        await harness.risk.set_kill_switch(engaged=True, reason="incident", now=NOW)

        verdict = await harness.server("risk").call_tool(
            "evaluate_trade",
            {
                "proposal": PROPOSAL,
                "instrument": INSTRUMENT.model_dump(mode="json"),
                "now": NOW.isoformat(),
            },
            role=Role.HERMES,
        )

        assert verdict.evaluation.approved is False
        assert verdict.approval_issued is False
        # RISK-041 s'y ajoute : `NOW` tombe dans la phase US_NEWS_BLACKOUT, et
        # le Risk Engine rapporte TOUS les motifs, pas seulement le premier.
        assert "RISK-021" in verdict.evaluation.failed_rules

    async def test_the_us_news_window_closes_the_door_on_its_own(self) -> None:
        """Le creneau 14h00-15h15 Paris interdit l'entree, kill switch ou non.

        Decouvert en integrant l'enrichissement : le Risk Engine recalcule
        lui-meme la phase, il ne se contente plus de ce qu'on lui transmet.
        """
        harness = await build_harness()

        verdict = await harness.server("risk").call_tool(
            "evaluate_trade",
            {
                "proposal": PROPOSAL,
                "instrument": INSTRUMENT.model_dump(mode="json"),
                "now": NOW.isoformat(),
            },
            role=Role.HERMES,
        )

        assert verdict.evaluation.approved is False
        assert "WINDOW_CLOSED" in verdict.evaluation.rejected_codes

    async def test_direction_is_never_chosen_by_the_risk_tools(self) -> None:
        """Le Risk Engine ne cree pas d'opportunite et ne choisit pas de sens."""
        harness = await build_harness()

        verdict = await harness.server("risk").call_tool(
            "evaluate_trade",
            {
                "proposal": {**PROPOSAL, "direction": Direction.LONG.value},
                "instrument": INSTRUMENT.model_dump(mode="json"),
                "now": NOW.isoformat(),
            },
            role=Role.HERMES,
        )

        assert verdict.evaluation.proposal.direction is Direction.LONG
