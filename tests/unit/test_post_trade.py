"""Post-trade (phase 11 — PLAN sections 99-104, MASTER section 46).

Critere de sortie : « chaque position cloturee possede un rapport post-trade
complet ». Deux exigences structurantes testees ici : le figeage precede
l'analyse, et le jugement porte sur le processus, pas sur le PnL.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from apps.post_trade import PostTradeAnalyzer
from domain.enums import Direction, TradeOutcome
from domain.models import Money, PositionSnapshot, PostTradeReport, Price
from engines.post_trade import (
    build_price_path,
    build_timeline,
    classify_outcome,
    render_markdown,
)
from infrastructure.monitoring import InMemorySnapshotRepository
from infrastructure.post_trade import DuplicatePostTradeReport, InMemoryPostTradeRepository
from tests.fixtures.execution import NOW, PAIR
from tests.fixtures.execution import Harness as ExecutionHarness
from tests.fixtures.mcp import make_position
from tests.fixtures.orchestrator import AS_OF, PROFILES

D = Decimal


def post_trade_payload(**overrides: object) -> dict[str, object]:
    """Sortie conforme au contrat `PostTradeAnalysis` (extra interdit)."""
    base: dict[str, object] = {
        "agent": "post_trade",
        "pair": "EUR_USD",
        "as_of": AS_OF.isoformat(),
        "summary": "Trade gagnant sur these confirmee, entree tardive.",
        "facts": [
            {
                "kind": "FACT",
                "text": "MFE de 80 pips pour un objectif a 100",
                "source": "post-trade.price_path",
            }
        ],
        "interpretations": [
            {"kind": "INFERENCE", "text": "L'objectif etait atteignable, la sortie a suffi."}
        ],
        "risks": [],
        "confidence": 0.8,
        "recommendation": "Surveiller le retard d'entree sur les prochains retests.",
        "sources": ["post-trade.timeline", "post-trade.price_path"],
        "outcome": "WIN",
        "decision_quality": 82,
        "fundamental": "CORRECT",
        "technical": "PARTIAL",
        "entry_timing": "LATE",
        "stop_quality": "GOOD",
        "target_quality": "TOO_CONSERVATIVE",
        "sizing_quality": "GOOD",
        "execution_quality": "GOOD",
        "what_worked": ["these confirmee"],
        "what_failed": ["entree apres le premier mouvement"],
        "unpredictable_factors": [],
        "candidate_lessons": ["entrer plus tot sur retest"],
    }
    base.update(overrides)
    return base


def closed_position(**overrides: object):
    base = make_position(entry="1.0800")
    return base.model_copy(
        update={
            "state": "CLOSED",
            "stop": Price(D("1.0750")),
            "target": Price(D("1.0900")),
            "opened_at": NOW,
            "closed_at": NOW + timedelta(hours=6),
            "realized_pnl": Money(amount=D(1000), currency="EUR"),
            **overrides,
        }
    )


def snapshot_at(position, *, mark: str, minutes: int) -> PositionSnapshot:
    return PositionSnapshot(
        source="test",
        position_id=str(position.id),
        pair=position.pair,
        direction=position.direction,
        at=NOW + timedelta(minutes=minutes),
        mark=Price(D(mark)),
        mark_time=NOW + timedelta(minutes=minutes),
        entry=position.filled_entry,
        stop=position.stop,
        target=position.target,
        quantity=position.quantity,
        unrealized_pnl=D(0),
        pnl_currency="USD",
    )


class TestOutcomeClassification:
    def test_a_positive_pnl_is_a_win(self) -> None:
        assert classify_outcome(Money(amount=D(100), currency="EUR")) is TradeOutcome.WIN

    def test_a_negative_pnl_is_a_loss(self) -> None:
        assert classify_outcome(Money(amount=D(-100), currency="EUR")) is TradeOutcome.LOSS

    def test_zero_and_unknown_are_flat(self) -> None:
        assert classify_outcome(Money(amount=D(0), currency="EUR")) is TradeOutcome.FLAT
        assert classify_outcome(None) is TradeOutcome.FLAT


class TestTimeline:
    def test_the_milestones_are_ordered(self) -> None:
        position = closed_position()

        timeline = build_timeline(position)

        kinds = [event.kind for event in timeline.events]
        assert "ORDER" in kinds
        assert "FILL" in kinds
        assert "EXIT" in kinds
        assert timeline.events == sorted(timeline.events, key=lambda e: e.at)

    def test_a_missing_decision_is_declared(self) -> None:
        timeline = build_timeline(closed_position())

        assert "DECISION_MISSING" in timeline.warnings

    def test_latencies_are_measured_when_possible(self) -> None:
        from tests.fixtures.orchestrator import make_decision

        position = closed_position()
        decision = make_decision()

        timeline = build_timeline(position, decision=decision)

        assert timeline.decision_to_fill_seconds is not None
        assert timeline.first("DECISION") is not None


class TestPricePath:
    def test_mae_and_mfe_come_from_snapshots(self) -> None:
        position = closed_position()
        snapshots = [
            snapshot_at(position, mark="1.0770", minutes=30),  # -30 pips
            snapshot_at(position, mark="1.0880", minutes=120),  # +80 pips
        ]

        path = build_price_path(position, snapshots)

        assert path.mae == D("0.0030")
        assert path.mfe == D("0.0080")
        assert path.sample_size == 2
        assert path.time_to_mae_seconds == 1800

    def test_without_snapshots_nothing_is_interpolated(self) -> None:
        """Un MAE credible et faux est pire qu'un MAE absent."""
        path = build_price_path(closed_position(), [])

        assert path.mae is None
        assert path.mfe is None
        assert "NO_SNAPSHOTS" in path.warnings[0]
        # La duree, elle, est connue sans instantane.
        assert path.time_in_trade_seconds == 6 * 3600

    def test_excursions_are_expressed_in_r(self) -> None:
        position = closed_position()
        path = build_price_path(position, [snapshot_at(position, mark="1.0900", minutes=60)])

        # Risque = 50 pips, MFE = 100 pips -> 2R.
        assert path.mfe_r == 2

    def test_without_a_stop_r_is_unavailable(self) -> None:
        position = closed_position(stop=None)

        path = build_price_path(position, [snapshot_at(position, mark="1.0900", minutes=60)])

        assert path.mfe_r is None
        assert any("NO_INITIAL_RISK" in warning for warning in path.warnings)

    def test_a_short_position_mirrors_the_excursions(self) -> None:
        position = closed_position(direction=Direction.SHORT, stop=Price(D("1.0850")))
        # Le prix monte : adverse pour un short.
        path = build_price_path(position, [snapshot_at(position, mark="1.0830", minutes=30)])

        assert path.mae == D("0.0030")
        assert path.mfe == 0


class TestMarkdownReport:
    def _report(self, **overrides: object) -> PostTradeReport:
        base: dict[str, object] = {
            "source": "test",
            "position_id": closed_position().id,
            "outcome": TradeOutcome.LOSS,
            "decision_quality": 86,
            "fundamental": "CORRECT",
            "technical": "CORRECT",
            "entry_timing": "GOOD",
            "stop_quality": "TOO_TIGHT",
            "target_quality": "GOOD",
            "sizing_quality": "GOOD",
            "execution_quality": "GOOD",
            "what_worked": ["these fondamentale confirmee"],
            "what_failed": ["stop trop serre pour la volatilite"],
            "candidate_lessons": ["elargir le buffer ATR en volatilite haute"],
        }
        base.update(overrides)
        return PostTradeReport.model_validate(base)

    def _snapshot(self):
        from domain.models import TradeClosureSnapshot
        from tests.fixtures.execution import VERSIONS

        position = closed_position()
        return TradeClosureSnapshot(
            source="test",
            position_id=str(position.id),
            pair=PAIR,
            direction=Direction.LONG,
            outcome=TradeOutcome.LOSS,
            strategy_versions=VERSIONS,
            entry=Price(D("1.0800")),
            stop=Price(D("1.0750")),
            target=Price(D("1.0900")),
            quantity=D(100000),
            opened_at=NOW,
            closed_at=NOW + timedelta(hours=6),
            timeline=build_timeline(position),
            price_path=build_price_path(position, []),
        )

    def test_the_rendering_is_deterministic(self) -> None:
        """Deux rendus identiques : un diff signale une reevaluation, pas un style."""
        snapshot, report = self._snapshot(), self._report()

        assert render_markdown(snapshot, report) == render_markdown(snapshot, report)

    def test_the_report_leads_with_process_not_pnl(self) -> None:
        markdown = render_markdown(self._snapshot(), self._report())

        assert "Qualite du processus" in markdown
        assert "Le resultat n'est pas le critere" in markdown
        assert "TOO_TIGHT" in markdown

    def test_price_path_reservations_are_visible(self) -> None:
        markdown = render_markdown(self._snapshot(), self._report())

        assert "Reserves sur le chemin de prix" in markdown

    def test_the_lesson_disclaimer_is_always_present(self) -> None:
        """SYSTEM-017 : un trade isole ne modifie aucune strategie."""
        markdown = render_markdown(self._snapshot(), self._report())

        assert "SYSTEM-017" in markdown


class TestAnalyzer:
    async def _analyzer(self, *, agent_ok: bool = True):
        from agents import AgentRunner
        from infrastructure.hermes import ScriptedInvoker

        harness = ExecutionHarness()
        invoker = ScriptedInvoker()
        if agent_ok:
            invoker.enqueue_payload("POST_TRADE_AGENT", post_trade_payload())
        else:
            invoker.enqueue_failure("POST_TRADE_AGENT", "TIMEOUT")

        reports = InMemoryPostTradeRepository()
        snapshots = InMemorySnapshotRepository()
        analyzer = PostTradeAnalyzer(
            harness.repository, snapshots, reports, AgentRunner(invoker, profiles=PROFILES)
        )
        return harness, analyzer, reports, snapshots

    async def test_a_closed_position_gets_a_full_report(self) -> None:
        harness, analyzer, reports, _ = await self._analyzer()
        position = closed_position()
        await harness.repository.insert_position(position)

        outcome = await analyzer.analyze(position, now=NOW + timedelta(hours=7))

        assert outcome.report is not None
        assert outcome.markdown is not None
        assert outcome.summary is not None
        assert len(reports) == 1

    async def test_the_dossier_is_frozen_before_the_agent_runs(self) -> None:
        """PLAN section 99 : figer d'abord, juger ensuite."""
        harness, analyzer, reports, _ = await self._analyzer(agent_ok=False)
        position = closed_position()
        await harness.repository.insert_position(position)

        outcome = await analyzer.analyze(position, now=NOW + timedelta(hours=7))

        # L'agent a echoue, mais le figeage existe : l'analyse est rejouable
        # sans perdre l'etat d'epoque.
        assert outcome.report is None
        assert outcome.agent_failure == "TIMEOUT"
        assert reports.snapshot_for(str(position.id)) is not None

    async def test_analyzing_twice_produces_a_single_report(self) -> None:
        """MASTER section 30 : l'idempotence vaut aussi pour le post-trade."""
        harness, analyzer, reports, _ = await self._analyzer()
        position = closed_position()
        await harness.repository.insert_position(position)

        await analyzer.analyze(position, now=NOW + timedelta(hours=7))
        second = await analyzer.analyze(position, now=NOW + timedelta(hours=8))

        assert second.duplicate is True
        assert len(reports) == 1

    async def test_an_open_position_is_refused(self) -> None:
        _, analyzer, _, _ = await self._analyzer()
        position = make_position()

        outcome = await analyzer.analyze(position, now=NOW)

        assert outcome.report is None
        assert "POSITION_NOT_CLOSED" in outcome.warnings[0]

    async def test_the_summary_reports_process_and_result(self) -> None:
        harness, analyzer, _, _ = await self._analyzer()
        position = closed_position()
        await harness.repository.insert_position(position)

        outcome = await analyzer.analyze(position, now=NOW + timedelta(hours=7))

        assert outcome.summary is not None
        assert "WIN" in outcome.summary.headline
        assert "processus" in outcome.summary.headline
        assert outcome.summary.candidate_lessons == ["entrer plus tot sur retest"]

    async def test_a_duplicate_report_is_refused_by_the_repository(self) -> None:
        reports = InMemoryPostTradeRepository()
        report = PostTradeReport(
            source="test",
            position_id=closed_position().id,
            outcome=TradeOutcome.WIN,
            decision_quality=80,
            fundamental="CORRECT",
            technical="CORRECT",
            entry_timing="GOOD",
            stop_quality="GOOD",
            target_quality="GOOD",
            sizing_quality="GOOD",
            execution_quality="GOOD",
        )
        await reports.save_report(report, markdown="x")

        with pytest.raises(DuplicatePostTradeReport):
            await reports.save_report(report, markdown="y")
