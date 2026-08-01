"""Pipeline de decision (PLAN section 79, MASTER section 42).

Le critere de sortie de la phase 7 est verifie ici et dans le scenario
complet : « Hermes est le seul composant produisant la decision metier
finale » — le pipeline applique, il ne decide jamais.
"""

from decimal import Decimal
from uuid import uuid4

from apps.orchestrator import PipelineOutcome, execution_request_id_for
from domain.enums import DecisionType, OrderStatus, SetupState
from domain.models import Price, Setup
from tests.fixtures.execution import NOW, PAIR, VERSIONS
from tests.fixtures.orchestrator import OrchestratorHarness, make_decision

D = Decimal


class TestSequence:
    """L'ordre de PLAN section 79 : persist -> risk -> gateway."""

    async def test_the_decision_is_persisted_before_the_risk_call(self) -> None:
        """Meme un TRADE refuse par le risk laisse sa trace persistee."""
        harness = OrchestratorHarness()
        # quality_score sous le minimum : le Risk Engine refusera.
        decision = make_decision(quality_score=10)

        result = await harness.pipeline.submit(decision, now=NOW)

        assert result.outcome is PipelineOutcome.RISK_REJECTED
        assert await harness.decisions.get(decision.id) is not None
        stored = await harness.decisions.outcome_of(decision.id)
        assert stored is not None
        assert stored[0] == "RISK_REJECTED"

    async def test_a_trade_never_reaches_the_broker_without_risk_approval(self) -> None:
        harness = OrchestratorHarness()
        decision = make_decision(quality_score=10)

        await harness.pipeline.submit(decision, now=NOW)

        assert len(harness.execution.repository) == 0

    async def test_an_approved_trade_executes_through_the_gateway(self) -> None:
        harness = OrchestratorHarness()
        decision = make_decision()

        result = await harness.pipeline.submit(decision, now=NOW)

        assert result.outcome is PipelineOutcome.EXECUTED
        assert result.execution is not None
        assert result.execution.order is not None
        assert result.execution.order.status is OrderStatus.FILLED
        # La requete d'execution est derivee de la decision : rejouable.
        assert result.execution.order.execution_request_id == execution_request_id_for(decision.id)

    async def test_the_approval_token_never_appears_in_the_result(self) -> None:
        """Le jeton est consomme par le Gateway ; il ne remonte jamais."""
        harness = OrchestratorHarness()

        result = await harness.pipeline.submit(make_decision(), now=NOW)

        assert result.evaluation is not None
        assert result.evaluation.approval is None


class TestIdempotence:
    async def test_resubmitting_the_same_decision_does_nothing(self) -> None:
        harness = OrchestratorHarness()
        decision = make_decision()

        first = await harness.pipeline.submit(decision, now=NOW)
        second = await harness.pipeline.submit(decision, now=NOW)

        assert first.outcome is PipelineOutcome.EXECUTED
        assert second.outcome is PipelineOutcome.DUPLICATE
        assert len(harness.execution.repository) == 1

    async def test_the_execution_request_id_is_deterministic(self) -> None:
        decision_id = uuid4()

        assert execution_request_id_for(decision_id) == execution_request_id_for(decision_id)
        assert execution_request_id_for(decision_id) != execution_request_id_for(uuid4())


class TestDeterministicGuards:
    async def test_an_incomplete_analysis_forbids_trade(self) -> None:
        """PLAN section 151 : le pipeline refuse, il n'invente pas un WAIT."""
        harness = OrchestratorHarness()
        decision = make_decision()

        result = await harness.pipeline.submit(decision, analysis_complete=False, now=NOW)

        assert result.outcome is PipelineOutcome.REFUSED
        assert result.detail == "ANALYSIS_INCOMPLETE"
        assert len(harness.execution.repository) == 0
        # La decision reste persistee : l'audit voit le refus.
        assert await harness.decisions.get(decision.id) is not None

    async def test_an_incomplete_trade_decision_is_refused(self) -> None:
        harness = OrchestratorHarness()
        decision = make_decision(entry=None)

        result = await harness.pipeline.submit(decision, now=NOW)

        assert result.outcome is PipelineOutcome.REFUSED
        assert result.detail is not None
        assert "entry" in result.detail

    async def test_an_incomplete_analysis_still_allows_wait(self) -> None:
        """WAIT/NO_TRADE restent possibles : c'est l'issue prevue du §151."""
        harness = OrchestratorHarness()
        decision = make_decision(
            decision=DecisionType.WAIT,
            entry=None,
            stop=None,
            target=None,
            watch_conditions=[{"type": "CANDLE_CLOSE", "pair": "EUR_USD"}],
        )

        result = await harness.pipeline.submit(decision, analysis_complete=False, now=NOW)

        assert result.outcome is PipelineOutcome.WATCHING


class TestWait:
    async def test_wait_creates_the_watch_conditions(self) -> None:
        harness = OrchestratorHarness()
        decision = make_decision(
            decision=DecisionType.WAIT,
            entry=None,
            stop=None,
            target=None,
            watch_conditions=[
                {"type": "CANDLE_CLOSE", "pair": "EUR_USD", "condition_payload": {"tf": "H1"}}
            ],
        )

        result = await harness.pipeline.submit(decision, now=NOW)

        assert result.outcome is PipelineOutcome.WATCHING
        assert len(result.watch_condition_ids) == 1
        active = await harness.watches.list_active(pair=PAIR)
        assert len(active) == 1
        assert active[0].condition_payload == {"tf": "H1"}

    async def test_a_wait_without_condition_is_flagged_never_repaired(self) -> None:
        """Un WAIT muet dormirait pour toujours : signale, jamais complete."""
        harness = OrchestratorHarness()
        decision = make_decision(decision=DecisionType.WAIT, entry=None, stop=None, target=None)

        result = await harness.pipeline.submit(decision, now=NOW)

        assert result.outcome is PipelineOutcome.WATCHING
        assert result.detail == "WAIT_WITHOUT_WATCH_CONDITION"
        assert await harness.watches.list_active() == []


class TestSetupTransitions:
    async def test_an_executed_trade_moves_the_setup_to_position_open(self) -> None:
        harness = OrchestratorHarness()
        setup = Setup(source="test", pair=PAIR, direction="LONG", strategy_versions=VERSIONS)
        await harness.setups.save(setup)

        await harness.pipeline.submit(make_decision(setup_id=setup.id), now=NOW)

        stored = await harness.setups.get(setup.id)
        assert stored is not None
        assert stored.state is SetupState.POSITION_OPEN

    async def test_cancel_deactivates_the_setup_watches(self) -> None:
        harness = OrchestratorHarness()
        setup = Setup(source="test", pair=PAIR, direction="LONG", strategy_versions=VERSIONS)
        await harness.setups.save(setup)
        wait = make_decision(
            decision=DecisionType.WAIT,
            entry=None,
            stop=None,
            target=None,
            setup_id=setup.id,
            watch_conditions=[{"type": "CANDLE_CLOSE", "pair": "EUR_USD"}],
        )
        await harness.pipeline.submit(wait, now=NOW)

        cancel = make_decision(
            id=uuid4(),
            decision=DecisionType.CANCEL,
            entry=None,
            stop=None,
            target=None,
            setup_id=setup.id,
        )
        result = await harness.pipeline.submit(cancel, now=NOW)

        assert result.outcome is PipelineOutcome.RECORDED
        assert await harness.watches.list_active() == []
        stored = await harness.setups.get(setup.id)
        assert stored is not None
        assert stored.state is SetupState.CANCELLED


class TestOtherDecisions:
    async def test_no_trade_is_recorded_without_any_action(self) -> None:
        harness = OrchestratorHarness()
        decision = make_decision(decision=DecisionType.NO_TRADE, entry=None, stop=None, target=None)

        result = await harness.pipeline.submit(decision, now=NOW)

        assert result.outcome is PipelineOutcome.RECORDED
        assert len(harness.execution.repository) == 0

    async def test_close_routes_to_the_gateway(self) -> None:
        harness = OrchestratorHarness()
        opened = await harness.pipeline.submit(make_decision(), now=NOW)
        assert opened.execution is not None
        assert opened.execution.position_id is not None
        position_id = opened.execution.position_id

        harness.execution.broker.set_price(PAIR, D("1.0850"))
        close = make_decision(
            id=uuid4(),
            decision=DecisionType.CLOSE,
            entry=None,
            stop=None,
            target=None,
            position_id=position_id,
        )
        result = await harness.pipeline.submit(close, now=NOW)

        assert result.outcome is PipelineOutcome.EXECUTED

    async def test_modify_without_position_is_refused(self) -> None:
        harness = OrchestratorHarness()
        decision = make_decision(
            decision=DecisionType.MODIFY, entry=None, stop="1.0800", target=None
        )

        result = await harness.pipeline.submit(decision, now=NOW)

        assert result.outcome is PipelineOutcome.REFUSED
        assert result.detail == "MODIFY_WITHOUT_POSITION_ID"

    async def test_a_widened_stop_is_refused_by_the_risk_engine_first(self) -> None:
        """PLAN section 97 : proposition -> re-evaluation Risk -> Gateway.

        RISK-014 arrete la modification avant meme d'atteindre le Gateway.
        """
        harness = OrchestratorHarness()
        opened = await harness.pipeline.submit(make_decision(), now=NOW)
        assert opened.execution is not None
        assert opened.execution.position_id is not None

        modify = make_decision(
            id=uuid4(),
            decision=DecisionType.MODIFY,
            entry=None,
            stop="1.0700",  # plus loin que 1.0770 : risque augmente
            target=None,
            position_id=opened.execution.position_id,
        )
        result = await harness.pipeline.submit(modify, now=NOW)

        assert result.outcome is PipelineOutcome.RISK_REJECTED
        assert result.detail is not None
        assert "RISK-014" in result.detail

    async def test_the_gateway_refuses_a_widened_stop_on_its_own(self) -> None:
        """Defense en profondeur : la meme regle tient sans le Risk Engine.

        Un appel direct au Gateway — court-circuitant le pipeline — doit
        echouer de la meme facon (EXEC-014). Les deux couches sont
        independantes : une erreur dans l'une est rattrapee par l'autre.
        """
        from domain.models import ModificationRequest

        harness = OrchestratorHarness()
        opened = await harness.pipeline.submit(make_decision(), now=NOW)
        assert opened.execution is not None
        assert opened.execution.position_id is not None

        direct = await harness.execution.gateway.modify(
            ModificationRequest(
                position_id=opened.execution.position_id, new_stop=Price(D("1.0700"))
            ),
            now=NOW,
        )

        assert direct.accepted is False
        assert direct.reason == "STOP_WIDENING_REFUSED"

    async def test_a_tightened_stop_passes_both_layers(self) -> None:
        harness = OrchestratorHarness()
        opened = await harness.pipeline.submit(make_decision(), now=NOW)
        assert opened.execution is not None
        assert opened.execution.position_id is not None

        modify = make_decision(
            id=uuid4(),
            decision=DecisionType.MODIFY,
            entry=None,
            stop="1.0800",  # resserre : risque reduit
            target=None,
            position_id=opened.execution.position_id,
        )
        result = await harness.pipeline.submit(modify, now=NOW)

        assert result.outcome is PipelineOutcome.EXECUTED

    async def test_closing_an_unknown_position_is_refused_by_risk(self) -> None:
        """PLAN section 98 : le Risk Engine verifie que la position existe."""
        harness = OrchestratorHarness()
        decision = make_decision(
            decision=DecisionType.CLOSE,
            entry=None,
            stop=None,
            target=None,
            position_id=uuid4(),
        )

        result = await harness.pipeline.submit(decision, now=NOW)

        assert result.outcome is PipelineOutcome.RISK_REJECTED
        assert result.detail is not None
        assert "POSITION_NOT_FOUND" in result.detail
