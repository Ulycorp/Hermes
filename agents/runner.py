"""Execution d'un agent analyste (PLAN sections 83 et 151).

Un seul chemin d'execution pour tous les agents : mission en instructions
systeme, contexte en prompt, contrat de sortie impose par `--json-schema`,
serveurs MCP du role via `--mcp-config` + `--strict-mcp-config` (ADR 004).

La regle de PLAN section 151 est appliquee ici et nulle part ailleurs :
timeout, JSON invalide, schema non respecte ou echec d'invocation produisent
`ANALYSIS_INCOMPLETE` — jamais un rapport devine, jamais une exception qui
laisserait l'appelant improviser.
"""

import json
from datetime import datetime
from typing import Any

from pydantic import ValidationError

from agents.spec import AgentSpec
from domain.enums import AgentRunStatus
from domain.models import AgentFailure, AgentRunResult, Pair
from infrastructure.hermes import (
    HermesInvocation,
    HermesInvoker,
    HermesProfile,
    InvocationResult,
)
from infrastructure.logging import get_logger

_logger = get_logger("agents.runner")


class AgentRunner:
    """Execute les agents declares dans `agents/catalogue.py`."""

    def __init__(
        self,
        invoker: HermesInvoker,
        *,
        profiles: dict[str, HermesProfile],
        mcp_config_dir: str | None = None,
    ) -> None:
        self._invoker = invoker
        self._profiles = profiles
        self._mcp_config_dir = mcp_config_dir

    def _profile_for(self, spec: AgentSpec) -> HermesProfile:
        profile = self._profiles.get(spec.role.value) or self._profiles.get("defaults")
        if profile is None:
            msg = f"aucun profil de modele pour {spec.role.value} (hermes/config/models.json)"
            raise KeyError(msg)
        return profile.model_copy(
            update={
                "timeout_seconds": spec.timeout_seconds,
                "max_budget_usd": spec.max_budget_usd,
            }
        )

    async def run(
        self,
        spec: AgentSpec,
        *,
        pair: Pair,
        as_of: datetime,
        trigger: str,
        context: dict[str, Any] | None = None,
    ) -> AgentRunResult:
        """Execute l'agent et valide sa sortie contre son contrat.

        Le contexte transmis est **etroit** (PLAN section 82) : la paire, le
        declencheur et ce que l'appelant juge necessaire — jamais tout
        l'historique du projet.
        """
        payload = {
            "pair": str(pair),
            "as_of": as_of.isoformat(),
            "trigger": trigger,
            **(context or {}),
        }
        invocation = HermesInvocation(
            role=spec.role.value,
            prompt=json.dumps(payload, ensure_ascii=False, sort_keys=True),
            output_schema=spec.output_model.model_json_schema(),
            system_prompt=spec.mission(),
            mcp_config_path=(
                f"{self._mcp_config_dir}/{spec.role.value}.json" if self._mcp_config_dir else None
            ),
        )
        result: InvocationResult = await self._invoker.invoke(
            invocation, profile=self._profile_for(spec)
        )

        if not result.ok or result.payload is None:
            failure = result.failure or AgentFailure(reason="INVOKER_ERROR")
            _logger.warning(
                "analyse incomplete",
                agent=spec.name,
                reason=failure.reason,
                pair=str(pair),
            )
            return AgentRunResult(
                agent=spec.name,
                status=AgentRunStatus.ANALYSIS_INCOMPLETE,
                failure=AgentFailure(reason=failure.reason, detail=failure.detail),
            )

        # L'identite est attribuee par le runner, jamais auto-declaree.
        document = {**result.payload, "agent": spec.name}
        try:
            report = spec.output_model.model_validate(document)
        except ValidationError as exc:
            _logger.warning(
                "sortie d'agent hors contrat",
                agent=spec.name,
                errors=len(exc.errors()),
                pair=str(pair),
            )
            return AgentRunResult(
                agent=spec.name,
                status=AgentRunStatus.ANALYSIS_INCOMPLETE,
                failure=AgentFailure(
                    reason="SCHEMA_MISMATCH",
                    detail="; ".join(
                        f"{'.'.join(str(loc) for loc in error['loc'])}: {error['msg']}"
                        for error in exc.errors()[:5]
                    ),
                ),
            )

        return AgentRunResult(agent=spec.name, status=AgentRunStatus.COMPLETED, report=report)


__all__ = ["AgentRunner"]
