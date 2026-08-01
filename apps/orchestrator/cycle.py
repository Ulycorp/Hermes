"""Cycle d'analyse : agents -> Hermes -> pipeline (FONCTIONNEMENT sections 13-19).

Le deroulement est celui du narratif d'execution :

    reveil (evenement ou cycle journalier)
        -> Fundamental / Technical / Portfolio Agents   (en analystes)
        -> Hermes consolide et esquisse sa decision
        -> si TRADE : Review Agent (contradicteur), puis decision finale
        -> DecisionPipeline (persistance -> risk -> gateway)

Deux regles deterministes vivent ici :

- **la revue precede tout TRADE autonome** (PLAN section 86) : le cycle
  n'invoque jamais le pipeline avec un TRADE qui n'a pas ete soumis au
  Review Agent ;
- **un agent en echec rend l'analyse incomplete** (PLAN section 151) : le
  drapeau est transmis au pipeline, qui refusera TRADE et MODIFY. Le cycle ne
  fabrique jamais une decision de substitution — decider appartient a Hermes.

Le Review Agent ne bloque pas mecaniquement : son rapport revient a Hermes
(MASTER section 4.4 : « le rapport revient a Hermes. Hermes decide »), qui
peut maintenir ou retirer son TRADE en connaissance de cause.
"""

import json
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from agents import FUNDAMENTAL, PORTFOLIO, REVIEW, TECHNICAL, AgentRunner
from apps.orchestrator.pipeline import DecisionPipeline, PipelineResult
from domain.clock import utc_now
from domain.enums import DecisionType
from domain.models import AgentRunResult, HermesDecision, Pair
from infrastructure.hermes import HermesInvocation, HermesInvoker, HermesProfile
from infrastructure.logging import get_logger
from mcp.common import Role

_logger = get_logger("orchestrator.cycle")

HERMES_ROLE = Role.HERMES.value


class CycleReport(BaseModel):
    """Compte rendu complet d'un cycle, pour l'audit et les tests."""

    model_config = ConfigDict(extra="forbid")

    pair: Pair
    trigger: str
    analyses: list[AgentRunResult]
    analysis_complete: bool
    #: Decision finale d'Hermes, None si Hermes n'a pas produit de decision
    #: valide (l'echec est alors dans `hermes_failure`).
    decision: HermesDecision | None = None
    hermes_failure: str | None = None
    review_ran: bool = False
    pipeline: PipelineResult | None = None


class HermesDecisionMaker:
    """Invoque Hermes et valide sa decision contre le contrat (PLAN section 78)."""

    def __init__(
        self,
        invoker: HermesInvoker,
        *,
        profile: HermesProfile,
        soul: str,
        mcp_config_path: str | None = None,
    ) -> None:
        self._invoker = invoker
        self._profile = profile
        self._soul = soul
        self._mcp_config_path = mcp_config_path

    async def decide(
        self,
        *,
        pair: Pair,
        trigger: str,
        analyses: list[AgentRunResult],
        analysis_complete: bool,
        session_id: str | None = None,
        resume: bool = False,
    ) -> HermesDecision | str:
        """Retourne la decision validee, ou la raison de l'echec (str).

        Hermes ne repond jamais en texte libre : `--json-schema` impose le
        contrat cote CLI, et la validation Pydantic le re-verifie ici — une
        sortie non conforme est un echec, pas une decision approximative.
        """
        dossier: dict[str, Any] = {
            "pair": str(pair),
            "trigger": trigger,
            "analysis_complete": analysis_complete,
            "reports": [run.model_dump(mode="json") for run in analyses],
        }
        if not analysis_complete:
            dossier["constraint"] = (
                "ANALYSIS_INCOMPLETE: au moins une analyse a echoue ; "
                "TRADE est interdit, decider WAIT ou NO_TRADE (PLAN section 151)."
            )
        invocation = HermesInvocation(
            role=HERMES_ROLE,
            prompt=json.dumps(dossier, ensure_ascii=False, sort_keys=True),
            output_schema=HermesDecision.model_json_schema(),
            system_prompt=self._soul,
            mcp_config_path=self._mcp_config_path,
            session_id=session_id,
            resume=resume,
        )
        result = await self._invoker.invoke(invocation, profile=self._profile)
        if not result.ok or result.payload is None:
            reason = result.failure.reason if result.failure else "INVOKER_ERROR"
            _logger.error("Hermes sans decision", pair=str(pair), reason=reason)
            return reason
        try:
            return HermesDecision.model_validate(result.payload)
        except ValidationError as exc:
            _logger.error("decision hors contrat", pair=str(pair), errors=len(exc.errors()))
            return "SCHEMA_MISMATCH"


class AnalysisCycle:
    """Orchestre un cycle complet d'analyse et de decision."""

    def __init__(
        self,
        runner: AgentRunner,
        hermes: HermesDecisionMaker,
        pipeline: DecisionPipeline,
    ) -> None:
        self._runner = runner
        self._hermes = hermes
        self._pipeline = pipeline

    async def run(
        self,
        pair: Pair,
        *,
        trigger: str,
        context: dict[str, Any] | None = None,
        human_approved: bool = False,
        now: datetime | None = None,
    ) -> CycleReport:
        at = now or utc_now()

        analyses = [
            await self._runner.run(spec, pair=pair, as_of=at, trigger=trigger, context=context)
            for spec in (FUNDAMENTAL, TECHNICAL, PORTFOLIO)
        ]
        analysis_complete = all(run.is_complete for run in analyses)

        outcome = await self._hermes.decide(
            pair=pair, trigger=trigger, analyses=analyses, analysis_complete=analysis_complete
        )
        if isinstance(outcome, str):
            return CycleReport(
                pair=pair,
                trigger=trigger,
                analyses=analyses,
                analysis_complete=analysis_complete,
                hermes_failure=outcome,
            )
        decision = outcome
        review_ran = False

        if decision.decision is DecisionType.TRADE:
            # PLAN section 86 : la revue precede tout trade autonome.
            dossier_context = {
                **(context or {}),
                "proposed_decision": decision.model_dump(mode="json"),
            }
            review = await self._runner.run(
                REVIEW, pair=pair, as_of=at, trigger=trigger, context=dossier_context
            )
            analyses.append(review)
            review_ran = review.is_complete
            analysis_complete = analysis_complete and review.is_complete

            final = await self._hermes.decide(
                pair=pair,
                trigger=trigger,
                analyses=analyses,
                analysis_complete=analysis_complete,
            )
            if isinstance(final, str):
                return CycleReport(
                    pair=pair,
                    trigger=trigger,
                    analyses=analyses,
                    analysis_complete=analysis_complete,
                    hermes_failure=final,
                    review_ran=review_ran,
                )
            decision = final

        result = await self._pipeline.submit(
            decision,
            analysis_complete=analysis_complete,
            human_approved=human_approved,
            now=at,
        )
        return CycleReport(
            pair=pair,
            trigger=trigger,
            analyses=analyses,
            analysis_complete=analysis_complete,
            decision=decision,
            review_ran=review_ran,
            pipeline=result,
        )


__all__ = ["AnalysisCycle", "CycleReport", "HermesDecisionMaker"]
