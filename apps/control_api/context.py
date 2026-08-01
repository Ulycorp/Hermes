"""Conteneur de dependances de la Control API (PLAN sections 116-119).

Separe des routes pour une raison precise : les routes doivent rester
**testables sans base**, et le conteneur doit rester **remplacable**. C'est le
meme choix qu'au `GatewayContext` de la phase 5 — un objet de composition
interne, pas un contrat de fil.

Le conteneur porte aussi la garantie centrale de la phase : aucune action de
supervision ne court-circuite un controle. `kill_switch` appelle le Risk
Engine, `request_close` passe par la re-evaluation Risk puis le Gateway. Le
dashboard n'a **aucun** acces broker.

Le drapeau `paused` est volontairement local a la supervision : il suspend le
declenchement de nouvelles analyses, sans toucher au Risk Engine ni aux
positions ouvertes. Mettre en pause n'est pas un kill switch, et confondre
les deux serait dangereux dans les deux sens.
"""

from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from domain.clock import utc_now
from domain.enums import DecisionType, EventStatus, LessonStatus, SetupState
from domain.models import CloseProposal, CloseRequest, Lesson, Pair
from gateways.execution import ExecutionGateway
from infrastructure.events import EventRepository
from infrastructure.hermes import DecisionRepository, SetupRepository
from infrastructure.logging import get_logger
from infrastructure.post_trade import PostTradeRepository
from infrastructure.risk import RiskService

_logger = get_logger("control-api.context")

#: Confirmation exigee pour lever le kill switch, identique a l'API risk :
#: il n'existe pas de chemin plus court par la supervision (RISK-021).
RELEASE_PHRASE = "RELEASE_KILL_SWITCH"


class AuditSink(Protocol):
    async def __call__(
        self,
        *,
        action: str,
        actor: str,
        reason: str,
        accepted: bool,
        detail: str,
        at: datetime,
    ) -> None: ...


class ChartBuilder(Protocol):
    """Assemble bougies et zones pour l'affichage (PLAN section 118).

    Les zones viennent du Zone Engine : le cockpit ne les recalcule pas, sans
    quoi il afficherait autre chose que ce sur quoi Hermes a decide.
    """

    async def __call__(self, pair: Pair, *, as_of: datetime | None) -> dict[str, Any]: ...


class LessonReader(Protocol):
    """Lecture des lecons (phases 12-13).

    Hermes peut s'en servir comme contexte, jamais comme autorite : le
    cockpit les affiche, il ne les applique pas (invariant 9).
    """

    async def __call__(self) -> list[Lesson]: ...


class AnalysisTrigger(Protocol):
    """Declenche un cycle d'analyse. Le cockpit ne decide jamais lui-meme."""

    async def __call__(self, pair: Pair, *, trigger: str, now: datetime) -> bool: ...


class ControlContext:
    """Assemble les lectures et les actions de supervision."""

    def __init__(
        self,
        *,
        risk: RiskService,
        gateway: ExecutionGateway,
        decisions: DecisionRepository,
        setups: SetupRepository,
        events: EventRepository,
        post_trade: PostTradeRepository,
        audit_sink: AuditSink | None = None,
        chart_builder: ChartBuilder | None = None,
        lesson_reader: LessonReader | None = None,
        analysis_trigger: AnalysisTrigger | None = None,
    ) -> None:
        self._risk = risk
        self._gateway = gateway
        self._decisions = decisions
        self._setups = setups
        self._events = events
        self._post_trade = post_trade
        self._audit_sink = audit_sink
        self._chart_builder = chart_builder
        self._lesson_reader = lesson_reader
        self._analysis_trigger = analysis_trigger
        self._paused = False
        self._pause_reason: str | None = None

    # ------------------------------------------------------------------ lecture

    async def status(self) -> dict[str, Any]:
        state = await self._risk.current_state()
        backlog = await self._events.count_by_status()
        return {
            "at": utc_now().isoformat(),
            "paused": self._paused,
            "pause_reason": self._pause_reason,
            "lock_state": state.lock_state.value,
            "kill_switch_engaged": state.kill_switch_engaged,
            "business_date": state.business_date.isoformat(),
            "open_positions": state.open_positions,
            "new_trades_today": state.new_trades_today,
            "events_backlog": {status.value: count for status, count in backlog.items()},
        }

    async def portfolio(self) -> dict[str, Any]:
        positions = await self._gateway.repository.list_positions(include_closed=False)
        state = await self._risk.current_state()
        return {
            "open_positions": len(positions),
            "reference_equity": state.reference_equity.model_dump(mode="json"),
            "daily_risk_reserved": state.daily_risk_reserved.model_dump(mode="json"),
            "positions": [position.model_dump(mode="json") for position in positions],
        }

    async def positions(self, *, include_closed: bool = False) -> dict[str, Any]:
        found = await self._gateway.repository.list_positions(include_closed=include_closed)
        return {"positions": [position.model_dump(mode="json") for position in found]}

    async def risk(self) -> dict[str, Any]:
        state = await self._risk.current_state()
        config = self._risk.config
        return {
            "state": state.model_dump(mode="json"),
            "limits": {
                "daily_risk_limit_pct": str(config.daily_risk_limit_pct),
                "max_new_trades_per_day": config.max_new_trades_per_day,
                "max_open_positions": config.max_open_positions,
                "min_reward_risk_ratio": str(config.min_reward_risk_ratio),
                "allowed_risk_levels": [str(level) for level in config.allowed_risk_levels],
            },
        }

    async def setups(self, *, state: SetupState | None = None) -> dict[str, Any]:
        states = [state] if state is not None else list(SetupState)
        found = [setup for value in states for setup in await self._setups.list_by_state(value)]
        return {"setups": [setup.model_dump(mode="json") for setup in found]}

    async def analyses(self, *, limit: int = 20) -> dict[str, Any]:
        """Rapports d'analystes, extraits des decisions persistees.

        Ils ne sont pas stockes separement : la decision porte le dossier qui
        l'a produite, et c'est la seule version qui fait foi.
        """
        recent = await self._decisions.list_recent(limit=limit)
        return {
            "decisions_with_analyses": [decision.model_dump(mode="json") for decision in recent]
        }

    async def decisions(
        self, *, limit: int = 50, decision: DecisionType | None = None
    ) -> dict[str, Any]:
        recent = await self._decisions.list_recent(limit=limit)
        if decision is not None:
            recent = [item for item in recent if item.decision is decision]
        return {"decisions": [item.model_dump(mode="json") for item in recent]}

    async def events(self, *, limit: int = 50, status: EventStatus | None = None) -> dict[str, Any]:
        recent = await self._events.list_recent(limit=limit)
        if status is not None:
            recent = [event for event in recent if event.status is status]
        return {
            "events": [
                {
                    **event.envelope.model_dump(mode="json"),
                    "status": event.status.value,
                    "attempts": event.attempts,
                    "last_error": event.last_error,
                }
                for event in recent
            ]
        }

    async def post_trade(self, *, limit: int = 20) -> dict[str, Any]:
        reports = await self._post_trade.list_reports(limit=limit)
        return {"reports": [report.model_dump(mode="json") for report in reports]}

    async def post_trade_markdown(self, position_id: str) -> str | None:
        return await self._post_trade.get_markdown(position_id)

    async def lessons(self) -> dict[str, Any]:
        if self._lesson_reader is None:
            return {"lessons": [], "warning": "AUCUN_DEPOT_DE_LECONS_CONFIGURE"}
        found = await self._lesson_reader()
        return {
            "lessons": [lesson.model_dump(mode="json") for lesson in found],
            "by_status": {
                status.value: len([item for item in found if item.status is status])
                for status in LessonStatus
            },
        }

    async def system_health(self) -> dict[str, Any]:
        state = await self._risk.current_state()
        backlog = await self._events.count_by_status()
        dead = backlog.get(EventStatus.DEAD_LETTER, 0)
        return {
            "risk_engine": "UP",
            "event_bus": "DEGRADED" if dead else "UP",
            "dead_letter_events": dead,
            "kill_switch_engaged": state.kill_switch_engaged,
            "trading_blocked": state.lock_state.blocks_new_trades,
        }

    async def chart(self, pair: Pair, *, as_of: datetime | None = None) -> dict[str, Any]:
        if self._chart_builder is None:
            return {"pair": str(pair), "warning": "AUCUN_MOTEUR_DE_GRAPHIQUE_CONFIGURE"}
        return await self._chart_builder(pair, as_of=as_of)

    async def decision_dossier(self, decision_id: UUID) -> dict[str, Any] | None:
        decision = await self._decisions.get(decision_id)
        if decision is None:
            return None
        outcome = await self._decisions.outcome_of(decision_id)
        return {
            "decision": decision.model_dump(mode="json"),
            "outcome": outcome[0] if outcome else None,
            "outcome_detail": outcome[1] if outcome else None,
        }

    # ------------------------------------------------------------------ actions

    async def pause(self, reason: str) -> tuple[bool, str]:
        """Suspend le declenchement de nouvelles analyses.

        Ne touche ni au Risk Engine ni aux positions ouvertes : une pause
        n'est pas un kill switch, et les positions en cours restent gerees
        (PLAN section 154 : la securite des positions ouvertes prime).
        """
        self._paused = True
        self._pause_reason = reason
        return (True, "ANALYSES_SUSPENDUES")

    async def resume(self, reason: str) -> tuple[bool, str]:
        self._paused = False
        self._pause_reason = None
        return (True, "ANALYSES_REPRISES")

    async def kill_switch(
        self, *, engage: bool, reason: str, confirm_release: str | None
    ) -> tuple[bool, str]:
        if not engage and confirm_release != RELEASE_PHRASE:
            return (False, f"CONFIRMATION_REQUISE: {RELEASE_PHRASE}")
        state = await self._risk.set_kill_switch(engaged=engage, reason=reason)
        return (True, state.lock_state.value)

    async def request_analysis(self, pair: Pair, reason: str) -> tuple[bool, str]:
        if self._paused:
            return (False, "SYSTEME_EN_PAUSE")
        if self._analysis_trigger is None:
            return (False, "AUCUN_DECLENCHEUR_CONFIGURE")
        decided = await self._analysis_trigger(pair, trigger="HUMAN_REQUEST", now=utc_now())
        return (True, "DECISION_PRODUITE" if decided else "AUCUNE_DECISION")

    async def cancel_setup(self, setup_id: UUID, reason: str) -> tuple[bool, str]:
        setup = await self._setups.get(setup_id)
        if setup is None:
            return (False, "SETUP_INTROUVABLE")
        await self._setups.save(setup.model_copy(update={"state": SetupState.CANCELLED}))
        return (True, "SETUP_ANNULE")

    async def request_close(self, position_id: UUID, reason: str) -> tuple[bool, str]:
        """Demande une cloture : Risk puis Gateway, jamais le broker en direct."""
        position = await self._gateway.repository.get_position(position_id)
        verdict = self._risk.evaluate_closure(
            CloseProposal(position_id=position_id, reason=reason), position
        )
        if not verdict.approved:
            return (False, f"{verdict.reason} [{', '.join(verdict.failed_rules)}]")
        result = await self._gateway.close(CloseRequest(position_id=position_id))
        return (result.accepted, result.reason)

    # ------------------------------------------------------------------ audit

    @property
    def audit(self) -> AuditSink | None:
        return self._audit_sink

    @property
    def paused(self) -> bool:
        return self._paused


__all__ = ["RELEASE_PHRASE", "AuditSink", "ControlContext"]
