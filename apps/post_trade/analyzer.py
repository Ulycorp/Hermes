"""Analyse post-trade (MASTER section 46, PLAN sections 99-104).

Les treize etapes du document, dans l'ordre :

     1. figer les donnees          -> `TradeClosureSnapshot` immuable
     2. reconstruire la timeline   -> moteur, deterministe
     3-9. comparer et analyser     -> Post-Trade Agent, sur dossier complet
    10. produire le rapport        -> `PostTradeReport` persiste
    11. resumer pour Hermes        -> `PostTradeSummary`
    12. creer les lecons candidates-> `OBSERVATION`, jamais une regle
    13. indexer pour retrieval     -> delegue a la phase 12

Ce qui est **calcule** (chronologie, MAE/MFE, R realise) l'est par du code ;
ce qui est **juge** (qualite du processus) l'est par l'agent. La separation
est celle de l'invariant 3, et elle est visible dans la signature : le moteur
produit le dossier, l'agent le lit.

Idempotence : un `POSITION_CLOSED` rejoue ne produit pas un second rapport
(MASTER section 30). C'est verifie sur `position_id`.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from agents import POST_TRADE, AgentRunner
from domain.clock import utc_now
from domain.enums import AgentRunStatus
from domain.models import (
    HermesDecision,
    Position,
    PostTradeAnalysis,
    PostTradeReport,
    PostTradeSummary,
    TradeClosureSnapshot,
)
from domain.models.analysis import AnalystReport
from engines.post_trade import build_price_path, build_timeline, classify_outcome, render_markdown
from infrastructure.logging import get_logger
from infrastructure.metrics import post_trade_reports_total
from infrastructure.monitoring import SnapshotRepository
from infrastructure.post_trade import PostTradeRepository
from mcp.common.ports import PositionReadPort

_logger = get_logger("post-trade")


class AnalysisOutcome(BaseModel):
    """Resultat d'une analyse post-trade."""

    model_config = ConfigDict(extra="forbid")

    position_id: str
    #: True si un rapport existait deja : rien n'a ete refait.
    duplicate: bool = False
    snapshot: TradeClosureSnapshot | None = None
    report: PostTradeReport | None = None
    summary: PostTradeSummary | None = None
    markdown: str | None = None
    #: Renseigne quand l'agent a echoue : le dossier fige existe quand meme.
    agent_failure: str | None = None
    warnings: list[str] = Field(default_factory=list)


class PostTradeAnalyzer:
    """Produit le rapport post-trade d'une position clos."""

    def __init__(
        self,
        positions: PositionReadPort,
        snapshots: SnapshotRepository,
        reports: PostTradeRepository,
        runner: AgentRunner,
    ) -> None:
        self._positions = positions
        self._snapshots = snapshots
        self._reports = reports
        self._runner = runner

    async def analyze(
        self,
        position: Position,
        *,
        decision: HermesDecision | None = None,
        analyses: list[AnalystReport] | None = None,
        risk_evaluation: dict[str, object] | None = None,
        risk_evaluated_at: datetime | None = None,
        now: datetime | None = None,
    ) -> AnalysisOutcome:
        at = now or utc_now()
        key = str(position.id)

        # -- 0. Idempotence : un rejeu ne produit pas un second rapport.
        if await self._reports.exists_for_position(key):
            _logger.info("analyse post-trade deja produite", position_id=key)
            return AnalysisOutcome(position_id=key, duplicate=True)

        if position.closed_at is None or position.opened_at is None:
            return AnalysisOutcome(
                position_id=key, warnings=["POSITION_NOT_CLOSED: analyse impossible"]
            )

        # -- 1-2-3. Figer, reconstruire la chronologie et le chemin de prix.
        reports = analyses or []
        timeline = build_timeline(
            position,
            decision=decision,
            analyses=reports,
            risk_evaluated_at=risk_evaluated_at,
        )
        path = build_price_path(position, await self._snapshots.list_for_position(key))
        outcome = classify_outcome(position.realized_pnl)

        snapshot = TradeClosureSnapshot(
            source="post-trade",
            position_id=key,
            decision_id=str(position.decision_id) if position.decision_id else None,
            setup_id=str(position.setup_id) if position.setup_id else None,
            pair=position.pair,
            direction=position.direction,
            outcome=outcome,
            strategy_versions=(
                decision.strategy_versions if decision is not None else _unknown_versions()
            ),
            entry=position.filled_entry or position.requested_entry,
            stop=position.stop,
            target=position.target,
            exit_price=None,
            quantity=position.quantity,
            realized_pnl=position.realized_pnl,
            slippage=position.slippage,
            opened_at=position.opened_at,
            closed_at=position.closed_at,
            close_reason=None,
            timeline=timeline,
            price_path=path,
            analyses=[report.model_dump(mode="json") for report in reports],
            decision=decision.model_dump(mode="json") if decision is not None else None,
            risk_evaluation=risk_evaluation,
            correlation_id=position.correlation_id,
        )
        await self._reports.save_snapshot(snapshot)

        # -- 4-9. Jugement du processus par l'agent, sur dossier complet.
        run = await self._runner.run(
            POST_TRADE,
            pair=position.pair,
            as_of=at,
            trigger="POSITION_CLOSED",
            context={"closure_snapshot": snapshot.model_dump(mode="json")},
        )
        if run.status is AgentRunStatus.ANALYSIS_INCOMPLETE or not isinstance(
            run.report, PostTradeAnalysis
        ):
            reason = run.failure.reason if run.failure else "UNKNOWN"
            _logger.warning("analyse post-trade incomplete", position_id=key, reason=reason)
            # Le dossier fige reste : l'analyse pourra etre relancee sans
            # perdre l'etat d'epoque (c'est tout l'interet du figeage).
            return AnalysisOutcome(
                position_id=key,
                snapshot=snapshot,
                agent_failure=reason,
                warnings=["AGENT_INCOMPLETE: rapport non produit, dossier conserve"],
            )

        # -- 10-11-12. Rapport, resume pour Hermes, lecons candidates.
        analysis = run.report
        report = PostTradeReport(
            source="post-trade",
            position_id=position.id,
            setup_id=position.setup_id,
            decision_id=position.decision_id,
            outcome=analysis.outcome,
            decision_quality=analysis.decision_quality,
            fundamental=analysis.fundamental,
            technical=analysis.technical,
            entry_timing=analysis.entry_timing,
            stop_quality=analysis.stop_quality,
            target_quality=analysis.target_quality,
            sizing_quality=analysis.sizing_quality,
            execution_quality=analysis.execution_quality,
            what_worked=analysis.what_worked,
            what_failed=analysis.what_failed,
            unpredictable_factors=analysis.unpredictable_factors,
            candidate_lessons=analysis.candidate_lessons,
            mae=path.mae,
            mfe=path.mfe,
            time_in_trade_seconds=path.time_in_trade_seconds,
            correlation_id=position.correlation_id,
        )
        markdown = render_markdown(snapshot, report)
        await self._reports.save_report(report, markdown=markdown)
        post_trade_reports_total.labels(outcome=report.outcome.value).inc()

        summary = PostTradeSummary(
            position_id=key,
            pair=position.pair,
            outcome=report.outcome,
            decision_quality=report.decision_quality,
            realized_r=path.realized_r,
            headline=_headline(report, path.realized_r),
            candidate_lessons=report.candidate_lessons,
            currency=position.realized_pnl.currency if position.realized_pnl else None,
        )

        _logger.info(
            "analyse post-trade produite",
            position_id=key,
            outcome=report.outcome.value,
            decision_quality=report.decision_quality,
        )
        return AnalysisOutcome(
            position_id=key,
            snapshot=snapshot,
            report=report,
            summary=summary,
            markdown=markdown,
            warnings=list(path.warnings) + list(timeline.warnings),
        )


def _headline(report: PostTradeReport, realized_r: object) -> str:
    """Phrase de resume, deterministe : le resultat **et** le processus."""
    quality = (
        "processus solide"
        if report.decision_quality >= 70
        else "processus a revoir"
        if report.decision_quality >= 40
        else "processus defaillant"
    )
    r_part = f", {realized_r}R" if realized_r is not None else ""
    return f"{report.outcome.value}{r_part} — {quality} ({report.decision_quality}/100)"


def _unknown_versions() -> object:
    """Versions de strategie inconnues : marquees, jamais devinees."""
    from domain.models import StrategyVersionSet

    return StrategyVersionSet(fundamental="0.0.0", technical="0.0.0", risk="0.0.0")


__all__ = ["AnalysisOutcome", "PostTradeAnalyzer"]
