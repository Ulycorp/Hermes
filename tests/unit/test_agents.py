"""Agents analystes (phase 8 — MASTER sections 4 et 43, PLAN sections 81-87).

Critere de sortie de la phase : « chaque rapport arrive a Hermes et aucune
delegation ne possede de capacite d'execution ».
"""

import pytest

from agents import AGENTS, FUNDAMENTAL, PORTFOLIO, REVIEW, TECHNICAL, AgentRunner, AgentSpec
from domain.enums import AgentRunStatus, FundamentalBias, StatementKind, TechnicalVerdict
from domain.models import FundamentalAnalysis, ReviewReport
from infrastructure.hermes import ScriptedInvoker
from mcp.catalogue import CATALOGUE
from mcp.common import ANALYST_ROLES, AccessLevel, Role
from tests.fixtures.orchestrator import (
    AS_OF,
    PAIR,
    PROFILES,
    fundamental_payload,
    technical_payload,
)


class TestNoExecutionCapability:
    """Aucune delegation ne possede de capacite d'execution."""

    def test_every_agent_role_is_an_analyst(self) -> None:
        for spec in AGENTS.values():
            assert spec.role in ANALYST_ROLES, spec.name

    def test_no_agent_sees_a_single_write_tool(self) -> None:
        for spec in AGENTS.values():
            visible = CATALOGUE.visible_to(spec.role)
            assert all(tool.access is AccessLevel.READ for tool in visible), spec.name

    def test_no_agent_reaches_the_broker_write_server(self) -> None:
        for spec in AGENTS.values():
            assert "broker-write" not in spec.mcp_servers, spec.name

    def test_declaring_an_agent_with_a_non_analyst_role_fails(self) -> None:
        for role in (Role.HERMES, Role.EXECUTION_GATEWAY, Role.WATCHER):
            with pytest.raises(ValueError, match="analyste"):
                AgentSpec(
                    name="intrus",
                    role=role,
                    description="tentative",
                    prompt_path="agents/fundamental/PROMPT.md",
                    output_model=FundamentalAnalysis,
                )

    def test_servers_are_derived_from_the_role_never_declared(self) -> None:
        """Il n'existe aucun champ de serveurs a elargir par erreur."""
        assert "mcp_servers" not in {f.name for f in AgentSpec.__dataclass_fields__.values()}
        assert TECHNICAL.mcp_servers == ("market-data", "technical-analysis")
        assert FUNDAMENTAL.mcp_servers == ("macro-data", "market-data")


class TestCatalogue:
    def test_the_catalogue_holds_the_four_main_agents_plus_post_trade(self) -> None:
        """PLAN section 81 : commencer par les quatre principaux.

        `post_trade` s'y est ajoute en phase 11 (MASTER section 46) : il
        analyse une position **deja cloturee** et ne participe a aucun cycle
        de decision. La liste reste close — tout autre nom serait un analyste
        cree sans document pour le justifier.
        """
        assert set(AGENTS) == {
            "fundamental",
            "technical",
            "portfolio",
            "review",
            "post_trade",
        }

    def test_every_mission_file_exists_and_cites_rule_ids(self) -> None:
        import re

        for spec in AGENTS.values():
            mission = spec.mission()
            assert len(mission) > 200, spec.name
            cited = set(re.findall(r"\b(?:FUND|TECH|RISK|EXEC|SYSTEM)-\d{3}\b", mission))
            assert cited, f"{spec.name} : mission sans reference de regle"

    def test_cited_rule_ids_exist_in_the_matrix(self) -> None:
        import re
        from pathlib import Path

        matrix = (
            Path(__file__).resolve().parents[2]
            / "docs"
            / "architecture"
            / "business-rules-matrix.md"
        ).read_text(encoding="utf-8")
        known = set(re.findall(r"\b(?:FUND|TECH|RISK|EXEC|SYSTEM)-\d{3}\b", matrix))
        for spec in AGENTS.values():
            cited = set(re.findall(r"\b(?:FUND|TECH|RISK|EXEC|SYSTEM)-\d{3}\b", spec.mission()))
            unknown = cited - known
            assert not unknown, f"{spec.name} cite des regles inexistantes : {sorted(unknown)}"


class TestRunner:
    async def test_a_valid_output_becomes_a_typed_report(self) -> None:
        invoker = ScriptedInvoker()
        invoker.enqueue_payload("FUNDAMENTAL_AGENT", fundamental_payload())
        runner = AgentRunner(invoker, profiles=PROFILES)

        run = await runner.run(FUNDAMENTAL, pair=PAIR, as_of=AS_OF, trigger="DAILY_CYCLE")

        assert run.status is AgentRunStatus.COMPLETED
        assert isinstance(run.report, FundamentalAnalysis)
        assert run.report.bias is FundamentalBias.BULLISH
        assert run.report.facts[0].kind is StatementKind.FACT

    async def test_the_agent_identity_is_assigned_never_self_declared(self) -> None:
        invoker = ScriptedInvoker()
        invoker.enqueue_payload("FUNDAMENTAL_AGENT", fundamental_payload(agent="imposteur"))
        runner = AgentRunner(invoker, profiles=PROFILES)

        run = await runner.run(FUNDAMENTAL, pair=PAIR, as_of=AS_OF, trigger="DAILY_CYCLE")

        assert run.report is not None
        assert run.report.agent == "fundamental"

    @pytest.mark.parametrize("reason", ["TIMEOUT", "INVALID_JSON", "NONZERO_EXIT"])
    async def test_an_invocation_failure_is_analysis_incomplete(self, reason: str) -> None:
        """PLAN section 151 : jamais un rapport devine."""
        invoker = ScriptedInvoker()
        invoker.enqueue_failure("TECHNICAL_AGENT", reason)
        runner = AgentRunner(invoker, profiles=PROFILES)

        run = await runner.run(TECHNICAL, pair=PAIR, as_of=AS_OF, trigger="PRICE_ZONE_ENTERED")

        assert run.status is AgentRunStatus.ANALYSIS_INCOMPLETE
        assert run.report is None
        assert run.failure is not None
        assert run.failure.reason == reason

    async def test_an_off_contract_output_is_analysis_incomplete(self) -> None:
        invoker = ScriptedInvoker()
        invoker.enqueue_payload("TECHNICAL_AGENT", {"verdict": "WAIT"})
        runner = AgentRunner(invoker, profiles=PROFILES)

        run = await runner.run(TECHNICAL, pair=PAIR, as_of=AS_OF, trigger="PRICE_ZONE_ENTERED")

        assert run.status is AgentRunStatus.ANALYSIS_INCOMPLETE
        assert run.failure is not None
        assert run.failure.reason == "SCHEMA_MISMATCH"

    async def test_a_fact_without_source_is_rejected(self) -> None:
        """PLAN section 83 : un FACT sans source est une hypothese mal etiquetee."""
        invoker = ScriptedInvoker()
        payload = technical_payload()
        payload["facts"] = [{"kind": "FACT", "text": "Dow BULLISH"}]
        invoker.enqueue_payload("TECHNICAL_AGENT", payload)
        runner = AgentRunner(invoker, profiles=PROFILES)

        run = await runner.run(TECHNICAL, pair=PAIR, as_of=AS_OF, trigger="X")

        assert run.status is AgentRunStatus.ANALYSIS_INCOMPLETE

    async def test_the_context_sent_is_narrow(self) -> None:
        """PLAN section 82 : le sous-agent ne recoit que le necessaire."""
        invoker = ScriptedInvoker()
        invoker.enqueue_payload("PORTFOLIO_AGENT", technical_payload())
        runner = AgentRunner(invoker, profiles=PROFILES)

        await runner.run(PORTFOLIO, pair=PAIR, as_of=AS_OF, trigger="X", context={"note": "cible"})

        sent = invoker.invocations[-1]
        assert '"pair": "EUR_USD"' in sent.prompt
        assert '"note": "cible"' in sent.prompt
        assert sent.system_prompt is not None
        assert "Portfolio Agent" in sent.system_prompt

    async def test_the_output_schema_is_the_agent_contract(self) -> None:
        invoker = ScriptedInvoker()
        invoker.enqueue_failure("REVIEW_AGENT", "TIMEOUT")
        runner = AgentRunner(invoker, profiles=PROFILES)

        await runner.run(REVIEW, pair=PAIR, as_of=AS_OF, trigger="X")

        sent = invoker.invocations[-1]
        assert sent.output_schema == ReviewReport.model_json_schema()


class TestVocabulary:
    def test_the_technical_verdict_matches_master_4_2(self) -> None:
        assert {member.value for member in TechnicalVerdict} == {
            "TRADE_CANDIDATE",
            "WAIT",
            "INVALID",
        }

    def test_statement_kinds_match_plan_83(self) -> None:
        assert {member.value for member in StatementKind} == {
            "FACT",
            "INFERENCE",
            "HYPOTHESIS",
        }
