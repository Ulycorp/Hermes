"""Pipeline de decision (PLAN section 79, MASTER section 42).

    « Hermes decision -> validate schema -> persist DB -> risk call.
      Jamais : decision -> broker -> persist later. »

Ce module est la partie **deterministe** de l'orchestrateur : Hermes produit
la decision (LLM), ce pipeline l'applique (code). La sequence est figee et
testee :

    1. validation du contrat        (Pydantic, a la frontiere)
    2. persistance                  (idempotente : cle primaire = decision_id)
    3. controles deterministes      (completude, analyse complete)
    4. Risk Engine                  (veto absolu, invariant 2)
    5. Execution Gateway            (seul chemin vers le broker, invariant 4)

L'`execution_request_id` est **derive du decision_id** (UUID5) : rejouer la
meme decision apres une panne retombe sur la meme requete d'execution, que le
Gateway dedoublonne — l'idempotence traverse toute la chaine
(MASTER section 30).

Le pipeline ne prend aucune decision : un TRADE incomplet ou fonde sur une
analyse `ANALYSIS_INCOMPLETE` est **refuse** (PLAN section 151), jamais
transforme en WAIT — fabriquer une decision serait decider a la place
d'Hermes (invariant 1).
"""

from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict

from domain.clock import utc_now
from domain.enums import (
    DecisionType,
    Direction,
    OrderSide,
    SetupState,
    TriangulationVerdict,
)
from domain.models import (
    CloseProposal,
    CloseRequest,
    ExecutionRequest,
    ExecutionResult,
    HermesDecision,
    InstrumentMetadata,
    ModificationProposal,
    ModificationRequest,
    RiskEvaluation,
    TradeProposal,
    WatchCondition,
)
from engines.risk import AnalysisFacts
from gateways.execution import ExecutionGateway
from infrastructure.execution import ExecutionRepository
from infrastructure.hermes import (
    DecisionRepository,
    DuplicateDecision,
    SetupRepository,
    WatchConditionRepository,
)
from infrastructure.logging import get_logger
from infrastructure.risk import RiskService

_logger = get_logger("orchestrator.pipeline")

#: Espace de nommage des identifiants derives : deterministe et versionne.
_EXECUTION_NAMESPACE = uuid5(NAMESPACE_URL, "hermes-forex/execution-request/v1")


def execution_request_id_for(decision_id: UUID) -> UUID:
    """Identifiant d'execution derive de la decision — rejouable a l'identique."""
    return uuid5(_EXECUTION_NAMESPACE, str(decision_id))


class PipelineOutcome(StrEnum):
    """Issue du traitement d'une decision, persistee avec elle."""

    #: Ordre accepte par le Gateway (place ou rempli).
    EXECUTED = "EXECUTED"
    #: Veto du Risk Engine (invariant 2).
    RISK_REJECTED = "RISK_REJECTED"
    #: Le Gateway a refuse (mode, jeton, idempotence...).
    EXECUTION_REFUSED = "EXECUTION_REFUSED"
    #: WAIT enregistre, conditions de surveillance creees.
    WATCHING = "WATCHING"
    #: Decision enregistree sans action (NO_TRADE, HOLD, CANCEL).
    RECORDED = "RECORDED"
    #: Refus deterministe du pipeline (decision incomplete, analyse incomplete).
    REFUSED = "REFUSED"
    #: Rejeu d'une decision deja traitee : aucune action.
    DUPLICATE = "DUPLICATE"


class PipelineResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    decision_id: UUID
    outcome: PipelineOutcome
    detail: str | None = None
    #: Evaluation du Risk Engine, **sans** le jeton d'approbation : le jeton
    #: a ete consomme par le Gateway et ne remonte jamais vers un LLM.
    evaluation: RiskEvaluation | None = None
    execution: ExecutionResult | None = None
    watch_condition_ids: list[UUID] = []


def _analysis_facts(decision: HermesDecision) -> AnalysisFacts:
    """Faits d'analyse que la base ne contient pas, tels que Hermes les declare.

    Ce qui passe par ici est volontairement minuscule : la devise porteuse du
    mouvement, la session et le type du setup, le verdict de triangulation.
    Ces quatre faits naissent du rapport qui vient d'etre produit et n'ont de
    trace nulle part ailleurs.

    Tout le reste des controles de session — appartenance a la watchlist, plan
    conditionnel, tier de liquidite, veto de fond, statut de la journee, phase,
    fenetre, blackout, temps restant avant l'entry lock et le flat — est relu
    en base ou recalcule par le Risk Engine, qui **ecrase** ce qui viendrait
    d'ici (plan §11.7). Le type `AnalysisFacts` rend cette asymetrie
    structurelle : il n'a aucun champ capable de desserrer une porte.
    """
    return AnalysisFacts(
        driver_currency=decision.driver_currency,
        setup_session=decision.setup_session,
        setup_type=decision.setup_type,
        triangulation=decision.triangulation or TriangulationVerdict.UNKNOWN,
    )


class DecisionPipeline:
    """Applique une `HermesDecision` en respectant l'ordre de PLAN section 79."""

    def __init__(
        self,
        decisions: DecisionRepository,
        watches: WatchConditionRepository,
        setups: SetupRepository,
        risk: RiskService,
        gateway: ExecutionGateway,
        *,
        instruments: Mapping[str, InstrumentMetadata],
        positions: ExecutionRepository | None = None,
    ) -> None:
        self._decisions = decisions
        self._watches = watches
        self._setups = setups
        self._risk = risk
        self._gateway = gateway
        self._instruments = dict(instruments)
        # Lecture des positions pour la re-evaluation Risk des MODIFY/CLOSE
        # (PLAN sections 97-98). A defaut, le Gateway reste seul juge — ses
        # propres controles sont inchanges.
        self._positions = positions or gateway.repository

    async def submit(
        self,
        decision: HermesDecision,
        *,
        analysis_complete: bool = True,
        human_approved: bool = False,
        now: datetime | None = None,
    ) -> PipelineResult:
        """Traite une decision de bout en bout.

        `analysis_complete=False` signale qu'au moins un agent requis a
        echoue (PLAN section 151) : la decision est persistee pour l'audit,
        mais aucun TRADE/MODIFY n'est execute dessus.
        """
        at = now or utc_now()

        # 2. Persistance avant toute action (PLAN section 79). Le rejeu est
        #    tranche par la base, jamais par un cache applicatif.
        try:
            await self._decisions.insert(decision)
        except DuplicateDecision:
            previous = await self._decisions.outcome_of(decision.id)
            detail = f"deja traitee : {previous[0]}" if previous else "deja persistee"
            _logger.info("decision rejouee", decision_id=str(decision.id), detail=detail)
            return PipelineResult(
                decision_id=decision.id, outcome=PipelineOutcome.DUPLICATE, detail=detail
            )

        _logger.info(
            "decision persistee",
            decision_id=str(decision.id),
            decision=decision.decision.value,
            pair=str(decision.pair) if decision.pair else None,
        )

        result = await self._dispatch(
            decision, analysis_complete=analysis_complete, human_approved=human_approved, at=at
        )
        await self._decisions.set_outcome(decision.id, result.outcome.value, result.detail)
        return result

    # ------------------------------------------------------------------ dispatch

    async def _dispatch(
        self,
        decision: HermesDecision,
        *,
        analysis_complete: bool,
        human_approved: bool,
        at: datetime,
    ) -> PipelineResult:
        # 3. Une action sur le marche exige une analyse complete
        #    (PLAN section 151). Le pipeline refuse, il n'invente pas un WAIT
        #    a la place d'Hermes.
        if decision.decision in {DecisionType.TRADE, DecisionType.MODIFY} and not analysis_complete:
            return self._refuse(decision, "ANALYSIS_INCOMPLETE")

        match decision.decision:
            case DecisionType.TRADE:
                return await self._handle_trade(decision, human_approved=human_approved, at=at)
            case DecisionType.WAIT:
                return await self._handle_wait(decision, at=at)
            case DecisionType.MODIFY:
                return await self._handle_modify(decision, at=at)
            case DecisionType.CLOSE:
                return await self._handle_close(decision, at=at)
            case DecisionType.CANCEL:
                return await self._handle_cancel(decision, at=at)
            case _:
                return await self._handle_recorded(decision, at=at)

    def _refuse(self, decision: HermesDecision, reason: str) -> PipelineResult:
        _logger.warning(
            "decision refusee par le pipeline",
            decision_id=str(decision.id),
            decision=decision.decision.value,
            reason=reason,
        )
        return PipelineResult(
            decision_id=decision.id, outcome=PipelineOutcome.REFUSED, detail=reason
        )

    # ------------------------------------------------------------------ TRADE

    async def _handle_trade(
        self, decision: HermesDecision, *, human_approved: bool, at: datetime
    ) -> PipelineResult:
        missing = [
            field
            for field in ("pair", "direction", "entry", "stop", "target")
            if getattr(decision, field) is None
        ]
        if missing:
            return self._refuse(decision, f"INCOMPLETE_TRADE_DECISION: {', '.join(missing)}")
        assert decision.pair is not None  # noqa: S101 - etabli juste au-dessus
        assert decision.direction is not None  # noqa: S101
        assert decision.entry is not None  # noqa: S101
        assert decision.stop is not None  # noqa: S101
        assert decision.target is not None  # noqa: S101

        instrument = self._instruments.get(str(decision.pair))
        proposal = TradeProposal(
            decision_id=decision.id,
            correlation_id=decision.correlation_id,
            pair=decision.pair,
            direction=decision.direction,
            entry=decision.entry,
            stop=decision.stop,
            target=decision.target,
            quality_score=decision.quality_score,
            strategy_versions=decision.strategy_versions,
            data_as_of=decision.data_as_of,
            expires_at=decision.expires_at,
        )

        # 4. Veto du Risk Engine. Le R/R declare par Hermes n'est jamais lu ;
        #    le moteur recalcule tout (RISK-010), y compris les controles de
        #    session, qu'il relit en base plutot que de les croire sur parole.
        evaluation = await self._risk.evaluate(
            proposal,
            instrument=instrument,
            now=at,
            analysis=_analysis_facts(decision),
        )
        if not evaluation.approved or evaluation.approval is None:
            await self._transition_setup(decision, SetupState.RISK_REJECTED)
            detail = f"{evaluation.reason} [{', '.join(evaluation.failed_rules)}]"
            return PipelineResult(
                decision_id=decision.id,
                outcome=PipelineOutcome.RISK_REJECTED,
                detail=detail,
                evaluation=evaluation.model_copy(update={"approval": None}),
            )

        # 5. Execution par le seul chemin autorise (invariant 4).
        request = ExecutionRequest(
            execution_request_id=execution_request_id_for(decision.id),
            decision_id=decision.id,
            approval=evaluation.approval,
            pair=decision.pair,
            side=OrderSide.BUY if decision.direction is Direction.LONG else OrderSide.SELL,
            quantity=evaluation.approval.max_quantity,
            requested_price=decision.entry,
            stop=decision.stop,
            target=decision.target,
            correlation_id=decision.correlation_id,
            human_approved=human_approved,
        )
        execution = await self._gateway.execute(request, now=at)

        sanitized = evaluation.model_copy(update={"approval": None})
        if execution.accepted:
            await self._transition_setup(decision, SetupState.POSITION_OPEN)
            return PipelineResult(
                decision_id=decision.id,
                outcome=PipelineOutcome.EXECUTED,
                detail=execution.reason,
                evaluation=sanitized,
                execution=execution,
            )
        await self._transition_setup(decision, SetupState.RISK_APPROVED)
        return PipelineResult(
            decision_id=decision.id,
            outcome=PipelineOutcome.EXECUTION_REFUSED,
            detail=execution.reason,
            evaluation=sanitized,
            execution=execution,
        )

    # ------------------------------------------------------------------ WAIT

    async def _handle_wait(self, decision: HermesDecision, *, at: datetime) -> PipelineResult:
        created: list[UUID] = []
        for spec in decision.watch_conditions:
            condition = WatchCondition(
                source="hermes-orchestrator",
                setup_id=decision.setup_id,
                type=spec.type,
                pair=spec.pair or decision.pair,
                condition_payload=dict(spec.condition_payload),
                expires_at=spec.expires_at,
                correlation_id=decision.correlation_id,
            )
            await self._watches.insert(condition, decision_id=decision.id)
            created.append(condition.id)

        await self._transition_setup(decision, SetupState.TECHNICAL_WAIT)

        # WAIT est un etat actif (FONCTIONNEMENT section 52) : sans condition
        # de surveillance, rien ne reveillera jamais Hermes. Signale, jamais
        # repare en silence.
        detail = None if created else "WAIT_WITHOUT_WATCH_CONDITION"
        if detail:
            _logger.warning("WAIT sans condition de surveillance", decision_id=str(decision.id))
        return PipelineResult(
            decision_id=decision.id,
            outcome=PipelineOutcome.WATCHING,
            detail=detail,
            watch_condition_ids=created,
        )

    # ------------------------------------------------------------------ autres

    async def _handle_recorded(self, decision: HermesDecision, *, at: datetime) -> PipelineResult:
        return PipelineResult(decision_id=decision.id, outcome=PipelineOutcome.RECORDED)

    async def _handle_modify(self, decision: HermesDecision, *, at: datetime) -> PipelineResult:
        """MODIFY : proposition -> re-evaluation Risk -> Gateway (PLAN section 97)."""
        if decision.position_id is None:
            return self._refuse(decision, "MODIFY_WITHOUT_POSITION_ID")
        if decision.stop is None and decision.target is None:
            return self._refuse(decision, "MODIFY_WITHOUT_CHANGES")

        proposal = ModificationProposal(
            decision_id=decision.id,
            position_id=decision.position_id,
            new_stop=decision.stop,
            new_target=decision.target,
            reason=decision.summary,
            correlation_id=decision.correlation_id,
        )
        position = await self._positions.get_position(decision.position_id)
        verdict = self._risk.evaluate_modification(proposal, position)
        if not verdict.approved:
            return PipelineResult(
                decision_id=decision.id,
                outcome=PipelineOutcome.RISK_REJECTED,
                detail=f"{verdict.reason} [{', '.join(verdict.failed_rules)}]",
            )

        request = ModificationRequest(
            position_id=decision.position_id,
            new_stop=decision.stop,
            new_target=decision.target,
            correlation_id=decision.correlation_id,
        )
        execution = await self._gateway.modify(request, now=at)
        outcome = (
            PipelineOutcome.EXECUTED if execution.accepted else PipelineOutcome.EXECUTION_REFUSED
        )
        return PipelineResult(
            decision_id=decision.id, outcome=outcome, detail=execution.reason, execution=execution
        )

    async def _handle_close(self, decision: HermesDecision, *, at: datetime) -> PipelineResult:
        """CLOSE : proposition -> verification Risk -> Gateway (PLAN section 98)."""
        if decision.position_id is None:
            return self._refuse(decision, "CLOSE_WITHOUT_POSITION_ID")

        proposal = CloseProposal(
            decision_id=decision.id,
            position_id=decision.position_id,
            reason=decision.summary,
            correlation_id=decision.correlation_id,
        )
        position = await self._positions.get_position(decision.position_id)
        verdict = self._risk.evaluate_closure(proposal, position)
        if not verdict.approved:
            return PipelineResult(
                decision_id=decision.id,
                outcome=PipelineOutcome.RISK_REJECTED,
                detail=f"{verdict.reason} [{', '.join(verdict.failed_rules)}]",
            )

        request = CloseRequest(
            position_id=decision.position_id, correlation_id=decision.correlation_id
        )
        execution = await self._gateway.close(request, now=at)
        outcome = (
            PipelineOutcome.EXECUTED if execution.accepted else PipelineOutcome.EXECUTION_REFUSED
        )
        return PipelineResult(
            decision_id=decision.id, outcome=outcome, detail=execution.reason, execution=execution
        )

    async def _handle_cancel(self, decision: HermesDecision, *, at: datetime) -> PipelineResult:
        if decision.setup_id is None:
            return self._refuse(decision, "CANCEL_WITHOUT_SETUP_ID")
        deactivated = await self._watches.deactivate_for_setup(decision.setup_id)
        await self._transition_setup(decision, SetupState.CANCELLED)
        return PipelineResult(
            decision_id=decision.id,
            outcome=PipelineOutcome.RECORDED,
            detail=f"watch_conditions_desactivees={deactivated}",
        )

    async def _transition_setup(self, decision: HermesDecision, state: SetupState) -> None:
        """Transition d'etat du setup lie, si la decision en reference un."""
        if decision.setup_id is None:
            return
        setup = await self._setups.get(decision.setup_id)
        if setup is None:
            _logger.warning(
                "setup reference introuvable",
                decision_id=str(decision.id),
                setup_id=str(decision.setup_id),
            )
            return
        await self._setups.save(setup.model_copy(update={"state": state}))


__all__ = [
    "DecisionPipeline",
    "PipelineOutcome",
    "PipelineResult",
    "execution_request_id_for",
]
