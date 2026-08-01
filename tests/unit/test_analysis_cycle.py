"""Cycle d'analyse et scenario complet (PLAN sections 80 et 86, MASTER section 42).

Le scenario du PLAN section 80 est rejoue integralement :

    fundamental bullish + technical WAIT  -> Hermes WAIT -> watch creee
    evenement « zone entered »            -> reveil
    technical confirmed                   -> Hermes TRADE -> review
    -> Risk approuve -> MockBroker rempli

Critere de sortie de la phase 7 : Hermes est le seul composant produisant la
decision metier finale — le cycle transmet, le pipeline applique, personne
d'autre ne decide.
"""

from decimal import Decimal

from apps.orchestrator import PipelineOutcome
from domain.enums import AgentRunStatus, DecisionType, OrderStatus, WatchConditionType
from tests.fixtures.execution import NOW, PAIR
from tests.fixtures.orchestrator import (
    OrchestratorHarness,
    hermes_decision_payload,
    review_payload,
)

D = Decimal


class TestPlanSection80Scenario:
    async def test_the_full_scenario_from_wait_to_filled(self) -> None:
        harness = OrchestratorHarness()

        # --- Acte 1 : fondamental bullish, technique pas pret -> WAIT.
        harness.enqueue_analysts(technical_verdict="WAIT")
        harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="WAIT"))

        first = await harness.cycle.run(PAIR, trigger="DAILY_CYCLE", now=NOW)

        assert first.decision is not None
        assert first.decision.decision is DecisionType.WAIT
        assert first.pipeline is not None
        assert first.pipeline.outcome is PipelineOutcome.WATCHING
        watches = await harness.watches.list_active(pair=PAIR)
        assert len(watches) == 1
        assert watches[0].type is WatchConditionType.CANDLE_CLOSE
        # Pas de TRADE : la revue n'a pas eu lieu, et aucun ordre n'existe.
        assert first.review_ran is False
        assert len(harness.execution.repository) == 0

        # --- Acte 2 : le prix entre dans la zone, Hermes est reveille,
        #     la confirmation est cloturee -> TRADE.
        harness.enqueue_analysts(technical_verdict="TRADE_CANDIDATE")
        harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="TRADE"))
        harness.invoker.enqueue_payload("REVIEW_AGENT", review_payload())
        harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="TRADE"))

        second = await harness.cycle.run(PAIR, trigger="PRICE_ZONE_ENTERED", now=NOW)

        assert second.decision is not None
        assert second.decision.decision is DecisionType.TRADE
        assert second.review_ran is True
        assert second.pipeline is not None
        assert second.pipeline.outcome is PipelineOutcome.EXECUTED
        assert second.pipeline.execution is not None
        assert second.pipeline.execution.order is not None
        assert second.pipeline.execution.order.status is OrderStatus.FILLED

    async def test_hermes_is_the_only_decision_producer(self) -> None:
        """Sans reponse d'Hermes, il n'existe aucune decision nulle part."""
        harness = OrchestratorHarness()
        harness.enqueue_analysts()
        # Aucune reponse HERMES programmee -> echec d'invocation.

        report = await harness.cycle.run(PAIR, trigger="DAILY_CYCLE", now=NOW)

        assert report.decision is None
        assert report.hermes_failure == "INVOKER_ERROR"
        assert report.pipeline is None
        assert len(harness.decisions) == 0
        assert len(harness.execution.repository) == 0


class TestReviewGate:
    async def test_review_always_runs_before_an_autonomous_trade(self) -> None:
        """PLAN section 86 : jamais de TRADE sans passage par le contradicteur."""
        harness = OrchestratorHarness()
        harness.enqueue_analysts(technical_verdict="TRADE_CANDIDATE")
        harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="TRADE"))
        harness.invoker.enqueue_payload("REVIEW_AGENT", review_payload())
        harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="TRADE"))

        report = await harness.cycle.run(PAIR, trigger="PRICE_ZONE_ENTERED", now=NOW)

        roles = [invocation.role for invocation in harness.invoker.invocations]
        assert "REVIEW_AGENT" in roles
        assert roles.index("REVIEW_AGENT") < len(roles) - 1  # revue avant la decision finale
        assert report.review_ran is True

    async def test_a_wait_does_not_trigger_the_review(self) -> None:
        harness = OrchestratorHarness()
        harness.enqueue_analysts()
        harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="WAIT"))

        report = await harness.cycle.run(PAIR, trigger="DAILY_CYCLE", now=NOW)

        roles = [invocation.role for invocation in harness.invoker.invocations]
        assert "REVIEW_AGENT" not in roles
        assert report.review_ran is False

    async def test_hermes_may_withdraw_its_trade_after_review(self) -> None:
        """Le rapport revient a Hermes ; Hermes decide (MASTER section 4.4)."""
        harness = OrchestratorHarness()
        harness.enqueue_analysts(technical_verdict="TRADE_CANDIDATE")
        harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="TRADE"))
        harness.invoker.enqueue_payload(
            "REVIEW_AGENT",
            review_payload(
                findings=[
                    {
                        "severity": "BLOCKING",
                        "topic": "event-risk",
                        "detail": "CPI US dans 2 heures.",
                        "rule_id": "TECH-039",
                    }
                ]
            ),
        )
        harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="NO_TRADE"))

        report = await harness.cycle.run(PAIR, trigger="PRICE_ZONE_ENTERED", now=NOW)

        assert report.decision is not None
        assert report.decision.decision is DecisionType.NO_TRADE
        assert len(harness.execution.repository) == 0


class TestAnalysisIncomplete:
    async def test_a_failed_agent_blocks_trade_but_not_wait(self) -> None:
        """PLAN section 151 : ANALYSIS_INCOMPLETE -> WAIT / NO_TRADE."""
        harness = OrchestratorHarness()
        harness.invoker.enqueue_failure("FUNDAMENTAL_AGENT", "TIMEOUT")
        harness.enqueue_analysts()  # technical + portfolio reussissent
        # Hermes, contraint, decide WAIT.
        harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="WAIT"))

        report = await harness.cycle.run(PAIR, trigger="DAILY_CYCLE", now=NOW)

        assert report.analysis_complete is False
        failed = [
            run for run in report.analyses if run.status is AgentRunStatus.ANALYSIS_INCOMPLETE
        ]
        assert len(failed) == 1
        assert report.pipeline is not None
        assert report.pipeline.outcome is PipelineOutcome.WATCHING

    async def test_a_trade_on_incomplete_analysis_is_refused_by_the_pipeline(self) -> None:
        """Si Hermes decide TRADE malgre la contrainte, le refus est deterministe."""
        harness = OrchestratorHarness()
        harness.invoker.enqueue_failure("FUNDAMENTAL_AGENT", "TIMEOUT")
        harness.enqueue_analysts()
        harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="TRADE"))
        harness.invoker.enqueue_payload("REVIEW_AGENT", review_payload())
        harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="TRADE"))

        report = await harness.cycle.run(PAIR, trigger="PRICE_ZONE_ENTERED", now=NOW)

        assert report.pipeline is not None
        assert report.pipeline.outcome is PipelineOutcome.REFUSED
        assert report.pipeline.detail == "ANALYSIS_INCOMPLETE"
        assert len(harness.execution.repository) == 0

    async def test_the_incomplete_constraint_is_written_into_the_dossier(self) -> None:
        harness = OrchestratorHarness()
        harness.invoker.enqueue_failure("FUNDAMENTAL_AGENT", "TIMEOUT")
        harness.enqueue_analysts()
        harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="NO_TRADE"))

        await harness.cycle.run(PAIR, trigger="DAILY_CYCLE", now=NOW)

        hermes_call = next(
            invocation for invocation in harness.invoker.invocations if invocation.role == "HERMES"
        )
        assert "ANALYSIS_INCOMPLETE" in hermes_call.prompt

    async def test_an_off_contract_hermes_decision_is_a_failure_not_a_guess(self) -> None:
        """PLAN section 78 : une sortie hors schema n'est jamais interpretee."""
        harness = OrchestratorHarness()
        harness.enqueue_analysts()
        harness.invoker.enqueue_payload("HERMES", {"decision": "ACHETE_TOUT"})

        report = await harness.cycle.run(PAIR, trigger="DAILY_CYCLE", now=NOW)

        assert report.decision is None
        assert report.hermes_failure == "SCHEMA_MISMATCH"
        assert len(harness.decisions) == 0
