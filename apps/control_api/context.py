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

Les dix-sept vues de la routine day trading (plan section 18.1) suivent la
meme discipline : elles lisent par un port **sans methode d'ecriture**
(`RoutineReadPort`), et une source absente repond `SOURCE_UNAVAILABLE` plutot
qu'un objet vide — un dashboard qui affiche une watchlist vide la ou il n'y a
pas de depot ment sur l'etat du systeme.

Toutes les heures locales affichees viennent du calendrier
(`TradingCalendarService`) : le cockpit ne convertit jamais vers l'heure de
Paris lui-meme (critere de fin de la section 3.10).
"""

from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from pydantic import BaseModel

from apps.control_api.alerts import Alert, AlertInputs, evaluate_alerts
from domain.clock import utc_now
from domain.enums import (
    DecisionType,
    EventStatus,
    LessonStatus,
    SetupState,
    TradingSession,
)
from domain.models import (
    CloseProposal,
    CloseRequest,
    ConditionalPlan,
    DailyPlanReview,
    DailyRoutineState,
    DailyWatchlist,
    DriverOfDay,
    FlatOperation,
    IntradayMap,
    Lesson,
    MorningBrief,
    NoTradeDecision,
    Pair,
    PostNewsPlan,
    RiskRegulatorState,
    SessionRange,
    SessionVwap,
    TimeStopPolicy,
    TradingDay,
    WeeklyReview,
)
from engines.calendar import ScheduledEvent, TradingCalendarService
from engines.post_trade import aggregate_no_trade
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

#: Statut rendu quand le cockpit n'a aucun moyen de lire une donnee. Distinct
#: de `MISSING`, qui dit « la source existe et n'a rien pour cette journee ».
SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"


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


class RoutineReadPort(Protocol):
    """Lecture de la journee de trading et de ses artefacts (section 18.1).

    Port volontairement **sans aucune methode d'ecriture** : le moindre
    `save` ici donnerait au cockpit un pouvoir que MASTER section 49 lui
    refuse. Le privilege minimal est ainsi verifie par le typage, comme pour
    les ports MCP.

    Chaque methode rend `None` (ou une sequence vide) quand la journee n'a
    pas produit l'artefact ; l'appelant en fait un statut explicite, jamais
    un objet vide.
    """

    async def trading_day(self, trading_date: date) -> TradingDay | None: ...

    async def routine_state(self, trading_date: date) -> DailyRoutineState | None: ...

    async def morning_brief(self, trading_date: date) -> MorningBrief | None: ...

    async def driver_of_day(self, trading_date: date) -> DriverOfDay | None: ...

    async def watchlist(self, trading_date: date) -> DailyWatchlist | None: ...

    async def conditional_plans(self, trading_date: date) -> Sequence[ConditionalPlan]: ...

    async def intraday_map(self, pair: Pair, trading_date: date) -> IntradayMap | None: ...

    async def asia_range(self, pair: Pair, trading_date: date) -> SessionRange | None: ...

    async def session_vwap(self, pair: Pair, trading_date: date) -> SessionVwap | None: ...

    async def scheduled_events(self, trading_date: date) -> Sequence[ScheduledEvent]: ...

    async def post_news_plans(self, trading_date: date) -> Sequence[PostNewsPlan]: ...

    async def risk_regulator(self, trading_date: date) -> RiskRegulatorState | None: ...

    async def time_stops(self) -> Sequence[TimeStopPolicy]: ...

    async def flat_operation(self, trading_date: date) -> FlatOperation | None: ...

    async def no_trade_decisions(self, trading_date: date) -> Sequence[NoTradeDecision]: ...

    async def plan_review(self, trading_date: date) -> DailyPlanReview | None: ...

    async def weekly_review(self, week_start: date) -> WeeklyReview | None: ...


class RoutineControlPort(Protocol):
    """Actions humaines de la section 18.4, executees par leurs proprietaires.

    Le cockpit ne les applique pas : il les **demande** au composant qui
    possede l'etat concerne (la journee de trading, la classification des
    instruments). Ces actions n'ouvrent, ne ferment et ne modifient aucune
    position — elles restreignent, jamais elles n'autorisent.
    """

    async def force_no_trade_day(
        self, *, trading_date: date, reason: str, actor: str, at: datetime
    ) -> tuple[bool, str]: ...

    async def pause_session(
        self, *, session: TradingSession, reason: str, actor: str, at: datetime
    ) -> tuple[bool, str]: ...

    async def disable_pair(
        self, *, pair: Pair, reason: str, actor: str, at: datetime
    ) -> tuple[bool, str]: ...

    async def acknowledge_incident(
        self, *, incident_id: str, reason: str, actor: str, at: datetime
    ) -> tuple[bool, str]: ...


class AlertObserver(Protocol):
    """Fournit les faits que le cockpit ne peut pas observer lui-meme.

    Reconciliation, joignabilite du broker, issue du flat, reaction BoJ :
    autant de constats produits par leurs proprietaires. Le cockpit n'a aucun
    acces broker et ne mesure rien — il assemble et applique des regles.
    """

    async def __call__(self, *, at: datetime) -> AlertInputs: ...


def _local(calendar: TradingCalendarService, moment: datetime) -> str:
    """Heure de la place, `HH:MM`, **toujours** via le calendrier (section 18.2)."""
    return calendar.business_datetime(moment).strftime("%H:%M")


def _unavailable(view: str) -> dict[str, Any]:
    """Reponse d'une vue sans source. Jamais un objet vide (section 5.6)."""
    return {
        "view": view,
        "status": SOURCE_UNAVAILABLE,
        "detail": "AUCUN_DEPOT_DE_ROUTINE_CONFIGURE",
    }


def _routine_view(
    view: str,
    trading_date: date,
    key: str,
    found: BaseModel | None,
    *,
    detail: str,
) -> dict[str, Any]:
    """Enveloppe commune : `OK` avec la donnee, ou `MISSING` avec son motif."""
    if found is None:
        return {
            "view": view,
            "trading_date": trading_date.isoformat(),
            "status": "MISSING",
            "detail": detail,
        }
    return {
        "view": view,
        "trading_date": trading_date.isoformat(),
        "status": "OK",
        key: found.model_dump(mode="json"),
    }


def _count_by(values: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items()))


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
        calendar: TradingCalendarService | None = None,
        routine: RoutineReadPort | None = None,
        routine_control: RoutineControlPort | None = None,
        alert_observer: AlertObserver | None = None,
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
        # Le calendrier est pur et sans etat : le construire par defaut ne
        # cree aucune dependance, et l'omettre priverait le cockpit de la
        # seule source d'heures de Paris autorisee.
        self._calendar = calendar or TradingCalendarService()
        self._routine = routine
        self._routine_control = routine_control
        self._alert_observer = alert_observer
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

    # ---------------------------------------------------- routine (section 18.1)

    def _day(self, trading_date: date | None) -> date:
        """Journee logique visee ; celle en cours par defaut (calendrier)."""
        return trading_date or self._calendar.trading_day_id(utc_now())

    async def trading_day(self, *, trading_date: date | None = None) -> dict[str, Any]:
        """Vue 1 : la journee logique et son statut."""
        if self._routine is None:
            return _unavailable("trading-day")
        day = self._day(trading_date)
        found = await self._routine.trading_day(day)
        bounds = self._calendar.trading_day_bounds(day)
        view = _routine_view(
            "trading-day", day, "trading_day", found, detail="aucune journee enregistree"
        )
        view["bounds"] = {
            "starts_at_utc": bounds[0].isoformat(),
            "ends_at_utc": bounds[1].isoformat(),
            "starts_at_local": _local(self._calendar, bounds[0]),
            "ends_at_local": _local(self._calendar, bounds[1]),
        }
        view["is_trading_day"] = self._calendar.is_trading_day(day)
        return view

    async def routine_state(self, *, trading_date: date | None = None) -> dict[str, Any]:
        """Vue 2 : ou en est reellement la machine de journee."""
        if self._routine is None:
            return _unavailable("routine")
        day = self._day(trading_date)
        found = await self._routine.routine_state(day)
        view = _routine_view("routine", day, "routine_state", found, detail="routine non demarree")
        # La phase est une lecture de l'horloge, l'etat une machine : les
        # afficher cote a cote rend visible le retard de la journee.
        view["clock_phase"] = self._calendar.current_phase(utc_now()).value
        return view

    async def current_phase(self, *, at: datetime | None = None) -> dict[str, Any]:
        """Vue 3 : phase courante et timeline en heures de Paris (section 18.2).

        Toutes les heures locales viennent du calendrier. Le cockpit ne
        connait pas le fuseau de la place et n'a pas a le connaitre.
        """
        moment = at or utc_now()
        day = self._calendar.trading_day_id(moment)
        upcoming = self._calendar.next_boundary(moment)
        return {
            "view": "phase",
            "at": moment.isoformat(),
            "status": "OK",
            "trading_date": day.isoformat(),
            "phase": self._calendar.current_phase(moment).value,
            "session": self._calendar.current_session(moment).value,
            "local_time": _local(self._calendar, moment),
            "friday_rule_active": self._calendar.is_friday_rule_active(moment),
            "entry_lock_local": _local(self._calendar, self._calendar.entry_lock(day)),
            "pre_flat_local": _local(self._calendar, self._calendar.pre_flat(day)),
            "flat_deadline_local": _local(self._calendar, self._calendar.flat_deadline(day)),
            "next_boundary": (
                {
                    "phase": upcoming[0].value,
                    "at_utc": upcoming[1].isoformat(),
                    "at_local": _local(self._calendar, upcoming[1]),
                }
                if upcoming is not None
                else None
            ),
            "timeline": [
                {
                    "phase": phase.value,
                    "starts_at_utc": start.isoformat(),
                    "starts_at_local": _local(self._calendar, start),
                }
                for phase, start in self._calendar.phase_boundaries(day)
            ],
        }

    async def morning_brief(self, *, trading_date: date | None = None) -> dict[str, Any]:
        """Vue 4 : le brief de 07h00, contexte obligatoire de la journee."""
        if self._routine is None:
            return _unavailable("morning-brief")
        day = self._day(trading_date)
        found = await self._routine.morning_brief(day)
        view = _routine_view(
            "morning-brief", day, "morning_brief", found, detail="aucun brief produit"
        )
        if found is not None:
            view["is_complete"] = found.is_complete
            view["is_validated"] = found.is_validated
        return view

    async def driver(self, *, trading_date: date | None = None) -> dict[str, Any]:
        """Vue 5 : le driver du jour et ses contradictions."""
        if self._routine is None:
            return _unavailable("driver")
        day = self._day(trading_date)
        found = await self._routine.driver_of_day(day)
        return _routine_view("driver", day, "driver", found, detail="aucun driver etabli")

    async def watchlist(self, *, trading_date: date | None = None) -> dict[str, Any]:
        """Vue 6 : la watchlist verrouillee du matin."""
        if self._routine is None:
            return _unavailable("watchlist")
        day = self._day(trading_date)
        found = await self._routine.watchlist(day)
        view = _routine_view(
            "watchlist", day, "watchlist", found, detail="aucune watchlist verrouillee"
        )
        if found is not None:
            view["is_locked"] = found.is_locked
        return view

    async def conditional_plans(self, *, trading_date: date | None = None) -> dict[str, Any]:
        """Vue 7 : les plans « si X alors Y » prepares le matin."""
        if self._routine is None:
            return _unavailable("plans")
        day = self._day(trading_date)
        plans = await self._routine.conditional_plans(day)
        return {
            "view": "plans",
            "trading_date": day.isoformat(),
            "status": "OK",
            "plans": [plan.model_dump(mode="json") for plan in plans],
        }

    async def intraday_map(self, pair: Pair, *, trading_date: date | None = None) -> dict[str, Any]:
        """Vue 8 : la carte des niveaux du jour, telle que le moteur l'a batie."""
        if self._routine is None:
            return _unavailable("intraday-map")
        day = self._day(trading_date)
        found = await self._routine.intraday_map(pair, day)
        view = _routine_view(
            "intraday-map", day, "intraday_map", found, detail="carte non calculee"
        )
        view["pair"] = str(pair)
        return view

    async def asia_range(self, pair: Pair, *, trading_date: date | None = None) -> dict[str, Any]:
        """Vue 9 : le range asiatique, finalise a 08h00 seulement."""
        if self._routine is None:
            return _unavailable("asia-range")
        day = self._day(trading_date)
        found = await self._routine.asia_range(pair, day)
        bounds = self._calendar.asia_range_bounds(day)
        view = _routine_view(
            "asia-range", day, "asia_range", found, detail="range asiatique non calcule"
        )
        view["pair"] = str(pair)
        view["window_local"] = (
            f"{_local(self._calendar, bounds[0])}-{_local(self._calendar, bounds[1])}"
        )
        if found is not None:
            view["is_final"] = found.is_final
        return view

    async def session_vwap(self, pair: Pair, *, trading_date: date | None = None) -> dict[str, Any]:
        """Vue 10 : le VWAP de session et sa qualite de donnee.

        Un VWAP absent reste absent : le spot Forex n'a pas de volume
        centralise, et un niveau calcule sur un volume synthetique serait un
        niveau que personne ne regarde (plan section 9.6).
        """
        if self._routine is None:
            return _unavailable("vwap")
        day = self._day(trading_date)
        found = await self._routine.session_vwap(pair, day)
        view = _routine_view("vwap", day, "session_vwap", found, detail="VWAP_UNAVAILABLE")
        view["pair"] = str(pair)
        if found is not None:
            view["is_usable"] = found.is_usable
        return view

    async def blackouts(self, pair: Pair, *, at: datetime | None = None) -> dict[str, Any]:
        """Vue 11 : les fenetres de silence en cours sur une paire.

        Sans source d'evenements, la reponse est `SOURCE_UNAVAILABLE` et non
        « aucun blackout » : afficher un silence rassurant faute de calendrier
        serait la pire des reponses possibles (ROUTINE-016).
        """
        if self._routine is None:
            return _unavailable("blackouts")
        moment = at or utc_now()
        day = self._calendar.trading_day_id(moment)
        events = await self._routine.scheduled_events(day)
        windows = self._calendar.blackouts_for(pair, moment, events)
        return {
            "view": "blackouts",
            "trading_date": day.isoformat(),
            "at": moment.isoformat(),
            "status": "OK",
            "pair": str(pair),
            "scheduled_events": len(events),
            "active": [
                {
                    "event_id": window.event_id,
                    "currency": window.currency,
                    "category": window.category,
                    "starts_at_utc": window.starts_at.isoformat(),
                    "ends_at_utc": window.ends_at.isoformat(),
                    "starts_at_local": _local(self._calendar, window.starts_at),
                    "ends_at_local": _local(self._calendar, window.ends_at),
                }
                for window in windows
            ],
        }

    async def post_news(self, *, trading_date: date | None = None) -> dict[str, Any]:
        """Vue 12 : les plans post-news et la reaction mesuree du marche."""
        if self._routine is None:
            return _unavailable("post-news")
        day = self._day(trading_date)
        plans = await self._routine.post_news_plans(day)
        return {
            "view": "post-news",
            "trading_date": day.isoformat(),
            "status": "OK",
            "plans": [plan.model_dump(mode="json") for plan in plans],
            "by_state": _count_by(str(plan.state.value) for plan in plans),
        }

    async def risk_regulator(self, *, trading_date: date | None = None) -> dict[str, Any]:
        """Vue 13 : l'etat du regulateur statistique et son multiplicateur."""
        if self._routine is None:
            return _unavailable("risk-regulator")
        day = self._day(trading_date)
        found = await self._routine.risk_regulator(day)
        return _routine_view(
            "risk-regulator", day, "regulator", found, detail="regulateur non evalue"
        )

    async def time_stops(self) -> dict[str, Any]:
        """Vue 14 : l'echeance de chaque position ouverte."""
        if self._routine is None:
            return _unavailable("time-stops")
        moment = utc_now()
        policies = await self._routine.time_stops()
        return {
            "view": "time-stops",
            "at": moment.isoformat(),
            "status": "OK",
            "policies": [
                {
                    **policy.model_dump(mode="json"),
                    "effective_deadline_utc": policy.effective_deadline.isoformat(),
                    "effective_deadline_local": _local(self._calendar, policy.effective_deadline),
                    "expired": policy.is_expired(moment),
                }
                for policy in policies
            ],
        }

    async def flat_status(self, *, trading_date: date | None = None) -> dict[str, Any]:
        """Vue 15 : le flat obligatoire, son echeance et son issue."""
        if self._routine is None:
            return _unavailable("flat-status")
        day = self._day(trading_date)
        found = await self._routine.flat_operation(day)
        view = _routine_view(
            "flat-status", day, "flat_operation", found, detail="flat non encore execute"
        )
        view["deadline_utc"] = self._calendar.flat_deadline(day).isoformat()
        view["deadline_local"] = _local(self._calendar, self._calendar.flat_deadline(day))
        if found is not None:
            view["is_clean"] = found.is_clean
        return view

    async def daily_journal(self, *, trading_date: date | None = None) -> dict[str, Any]:
        """Vue 16 : le journal du soir — refus agreges et revue de plan.

        L'agregation est faite par le moteur post-trade, pas par le cockpit :
        le dashboard affiche ce qui est calcule ailleurs, sinon deux comptages
        divergeraient.
        """
        if self._routine is None:
            return _unavailable("daily-journal")
        day = self._day(trading_date)
        refusals = await self._routine.no_trade_decisions(day)
        review = await self._routine.plan_review(day)
        journal = aggregate_no_trade(refusals, trading_date=day)
        return {
            "view": "daily-journal",
            "trading_date": day.isoformat(),
            "status": "OK",
            "no_trade_journal": journal.model_dump(mode="json"),
            "top_refusals": [item.model_dump(mode="json") for item in journal.top()],
            "plan_review": review.model_dump(mode="json") if review is not None else None,
        }

    async def weekly_review(self, *, week_start: date | None = None) -> dict[str, Any]:
        """Vue 17 : la revue du vendredi, proposition tant qu'elle n'est pas validee."""
        if self._routine is None:
            return _unavailable("weekly-review")
        day = self._day(None)
        start = week_start or day - timedelta(days=day.weekday())
        found = await self._routine.weekly_review(start)
        view: dict[str, Any] = {
            "view": "weekly-review",
            "week_start": start.isoformat(),
            "status": "OK" if found is not None else "MISSING",
        }
        if found is None:
            view["detail"] = "aucune revue hebdomadaire produite"
            return view
        view["weekly_review"] = found.model_dump(mode="json")
        # Une decision non validee reste une proposition (section 17.6).
        view["approved"] = found.approved_by is not None
        return view

    async def alerts(self, *, at: datetime | None = None) -> dict[str, Any]:
        """Alertes critiques (section 18.3), evaluees sans Hermes.

        La chaine est entierement deterministe : etat du Risk Engine, faits
        rapportes par l'observateur, regles chiffrees. Aucun agent, aucun
        modele — une panne du LLM n'eteint pas la sonnette.
        """
        moment = at or utc_now()
        inputs = (
            await self._alert_observer(at=moment)
            if self._alert_observer is not None
            else AlertInputs()
        )
        state = await self._risk.current_state()
        inputs = inputs.model_copy(
            update={
                "risk_state": state,
                "max_open_positions": self._risk.config.max_open_positions,
            }
        )
        found: tuple[Alert, ...] = evaluate_alerts(inputs, at=moment)
        return {
            "view": "alerts",
            "at": moment.isoformat(),
            "status": "OK",
            "observer_configured": self._alert_observer is not None,
            "alerts": [alert.model_dump(mode="json") for alert in found],
            "critical": sum(1 for alert in found if alert.severity == "CRITICAL"),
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

    async def force_no_trade_day(
        self, reason: str, *, actor: str, trading_date: date | None = None
    ) -> tuple[bool, str]:
        """Force la journee en NO_TRADE (section 18.4).

        Restrictive par construction : elle interdit de nouvelles entrees et
        ne touche ni aux positions ouvertes, ni au kill switch. C'est le
        proprietaire de la journee de trading qui l'applique — le cockpit ne
        fait que demander, et la demande est auditee.
        """
        if self._routine_control is None:
            return (False, "AUCUN_PILOTAGE_DE_ROUTINE_CONFIGURE")
        return await self._routine_control.force_no_trade_day(
            trading_date=self._day(trading_date), reason=reason, actor=actor, at=utc_now()
        )

    async def pause_session(
        self, session: TradingSession, reason: str, *, actor: str
    ) -> tuple[bool, str]:
        """Suspend une session de marche (section 18.4).

        Suspendre n'autorise jamais : une session en pause refuse de
        nouvelles entrees, elle n'en ouvre aucune.
        """
        if self._routine_control is None:
            return (False, "AUCUN_PILOTAGE_DE_ROUTINE_CONFIGURE")
        return await self._routine_control.pause_session(
            session=session, reason=reason, actor=actor, at=utc_now()
        )

    async def disable_pair(self, pair: Pair, reason: str, *, actor: str) -> tuple[bool, str]:
        """Retire une paire du perimetre tradable (section 18.4)."""
        if self._routine_control is None:
            return (False, "AUCUN_PILOTAGE_DE_ROUTINE_CONFIGURE")
        return await self._routine_control.disable_pair(
            pair=pair, reason=reason, actor=actor, at=utc_now()
        )

    async def acknowledge_incident(
        self, incident_id: str, reason: str, *, actor: str
    ) -> tuple[bool, str]:
        """Accuse reception d'un incident (section 18.4).

        L'acquittement trace une lecture humaine ; il ne corrige rien et ne
        leve aucun verrou — le kill switch se leve par son propre chemin,
        avec sa phrase de confirmation.
        """
        if self._routine_control is None:
            return (False, "AUCUN_PILOTAGE_DE_ROUTINE_CONFIGURE")
        return await self._routine_control.acknowledge_incident(
            incident_id=incident_id, reason=reason, actor=actor, at=utc_now()
        )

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


__all__ = [
    "RELEASE_PHRASE",
    "SOURCE_UNAVAILABLE",
    "AlertObserver",
    "AuditSink",
    "ControlContext",
    "RoutineControlPort",
    "RoutineReadPort",
]
