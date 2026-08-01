"""Control API : cockpit de supervision (PLAN sections 116-119).

    « Le dashboard n'est pas requis pour faire fonctionner le moteur
      autonome. » (MASTER section 49)

C'est la contrainte qui gouverne ce module : **la supervision observe, elle
ne pilote pas**. Les onze endpoints du PLAN section 116 sont en lecture
seule ; les six actions du section 117 ne court-circuitent rien — elles
passent par les memes composants et les memes controles que le reste du
systeme.

Deux points precis :

- `POST /control/kill-switch` appelle le Risk Engine, qui reste souverain.
  Il n'existe pas de chemin par lequel le dashboard leverait un verrou
  journalier ou modifierait une limite (MASTER section 22 : « risk override :
  interdit ») ;
- `POST /positions/{id}/request-close` **demande** une cloture : elle passe
  par la re-evaluation Risk puis le Gateway (PLAN sections 98 et 117), comme
  une decision d'Hermes. Le dashboard n'a aucun acces broker.

Toutes les actions sont auditees (PLAN section 117).

L'enrichissement day trading ajoute les dix-sept vues de la routine (plan
section 18.1), les alertes critiques (section 18.3) et quatre actions
humaines (section 18.4). Rien n'y change la nature du cockpit : les vues sont
en **lecture seule**, les heures locales viennent du calendrier, les alertes
sont evaluees par une fonction pure — donc sans Hermes — et les nouvelles
actions **restreignent** le systeme sans jamais l'autoriser a trader.
"""

from collections.abc import Awaitable
from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from domain.clock import utc_now
from domain.enums import DecisionType, EventStatus, SetupState, TradingSession
from domain.models import Pair
from infrastructure.logging import get_logger

_logger = get_logger("control-api.routes")

router = APIRouter(tags=["control"])


class ActionRequest(BaseModel):
    """Toute action humaine porte un motif : l'audit doit rester lisible."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=500)
    #: Identifiant de l'operateur, journalise avec l'action.
    actor: str = Field(default="dashboard", min_length=1, max_length=128)


class KillSwitchRequest(ActionRequest):
    engage: bool
    #: Exigee pour lever le verrou, jamais pour l'engager (RISK-021).
    confirm_release: str | None = None


class AnalysisRequest(ActionRequest):
    pair: Pair


class NoTradeDayRequest(ActionRequest):
    """Force la journee en NO_TRADE (PLAN section 18.4)."""

    #: Journee visee ; celle en cours par defaut, resolue par le calendrier.
    trading_date: date | None = None


class SessionPauseRequest(ActionRequest):
    session: TradingSession


class PairDisableRequest(ActionRequest):
    pair: Pair


class IncidentAckRequest(ActionRequest):
    incident_id: str = Field(min_length=1, max_length=128)


class ActionResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    accepted: bool
    action: str
    detail: str
    at: datetime


def _context(request: Request) -> Any:
    """Conteneur de dependances injecte au demarrage du service."""
    container = getattr(request.app.state, "control", None)
    if container is None:
        raise HTTPException(status_code=503, detail="CONTROL_CONTEXT_UNAVAILABLE")
    return container


Context = Annotated[Any, Depends(_context)]


async def _guarded[T](action: str, coroutine: Awaitable[T]) -> T:
    """Toute panne de dependance devient un 503 sans fuite de detail."""
    try:
        return await coroutine
    except Exception as exc:
        _logger.error(
            "lecture de supervision en echec",
            action=action,
            error_type=type(exc).__name__,
        )
        raise HTTPException(
            status_code=503, detail=f"DEPENDENCY_UNAVAILABLE: {type(exc).__name__}"
        ) from exc


# ---------------------------------------------------------------------------
# Lecture (PLAN section 116) — onze endpoints, tous en lecture seule
# ---------------------------------------------------------------------------


@router.get("/status", summary="Etat global du systeme")
async def status(context: Context) -> dict[str, Any]:
    return await _guarded("status", context.status())


@router.get("/portfolio", summary="Vue portefeuille agregee")
async def portfolio(context: Context) -> dict[str, Any]:
    return await _guarded("portfolio", context.portfolio())


@router.get("/positions", summary="Positions locales")
async def positions(context: Context, include_closed: bool = False) -> dict[str, Any]:
    return await _guarded("positions", context.positions(include_closed=include_closed))


@router.get("/risk", summary="Etat du Risk Engine")
async def risk(context: Context) -> dict[str, Any]:
    return await _guarded("risk", context.risk())


@router.get("/setups", summary="Setups suivis")
async def setups(context: Context, state: SetupState | None = None) -> dict[str, Any]:
    return await _guarded("setups", context.setups(state=state))


@router.get("/analyses", summary="Derniers rapports d'analystes")
async def analyses(
    context: Context, limit: int = Query(default=20, ge=1, le=200)
) -> dict[str, Any]:
    return await _guarded("analyses", context.analyses(limit=limit))


@router.get("/decisions", summary="Decisions d'Hermes")
async def decisions(
    context: Context,
    limit: int = Query(default=50, ge=1, le=500),
    decision: DecisionType | None = None,
) -> dict[str, Any]:
    return await _guarded("decisions", context.decisions(limit=limit, decision=decision))


@router.get("/events", summary="Evenements de l'Event Bus")
async def events(
    context: Context,
    limit: int = Query(default=50, ge=1, le=500),
    status: EventStatus | None = None,
) -> dict[str, Any]:
    return await _guarded("events", context.events(limit=limit, status=status))


@router.get("/post-trade", summary="Rapports post-trade")
async def post_trade(
    context: Context, limit: int = Query(default=20, ge=1, le=200)
) -> dict[str, Any]:
    return await _guarded("post-trade", context.post_trade(limit=limit))


@router.get("/post-trade/{position_id}", summary="Rapport post-trade lisible (Markdown)")
async def post_trade_markdown(context: Context, position_id: str) -> dict[str, Any]:
    markdown = await _guarded("post-trade-markdown", context.post_trade_markdown(position_id))
    if markdown is None:
        raise HTTPException(status_code=404, detail="POST_TRADE_REPORT_NOT_FOUND")
    return {"position_id": position_id, "markdown": markdown}


@router.get("/lessons", summary="Lecons et leur statut")
async def lessons(context: Context) -> dict[str, Any]:
    return await _guarded("lessons", context.lessons())


@router.get("/system-health", summary="Sante des composants")
async def system_health(context: Context) -> dict[str, Any]:
    return await _guarded("system-health", context.system_health())


@router.get("/charts/{pair_code}", summary="Donnees de graphique (zones du Zone Engine)")
async def chart(context: Context, pair_code: str, as_of: datetime | None = None) -> dict[str, Any]:
    """Bougies, swings, zones, indicateurs — **calcules par les moteurs**.

    PLAN section 118 : « les zones viennent du Zone Engine. Ne pas laisser le
    frontend les recalculer. » Un frontend qui retrace ses zones afficherait
    autre chose que ce sur quoi Hermes a decide.
    """
    try:
        pair = Pair(pair_code)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"paire invalide : {pair_code}") from exc
    return await _guarded("chart", context.chart(pair, as_of=as_of))


@router.get("/decisions/{decision_id}/dossier", summary="Dossier complet d'une decision")
async def decision_dossier(context: Context, decision_id: UUID) -> dict[str, Any]:
    """Vue de decision (PLAN section 119) : les rapports, la decision, le risk."""
    dossier: dict[str, Any] | None = await _guarded(
        "dossier", context.decision_dossier(decision_id)
    )
    if dossier is None:
        raise HTTPException(status_code=404, detail="DECISION_NOT_FOUND")
    return dossier


# ---------------------------------------------------------------------------
# Routine day trading (PLAN section 18.1) — dix-sept vues, lecture seule
# ---------------------------------------------------------------------------


def _pair(pair_code: str) -> Pair:
    """Paire validee ; 422 plutot qu'une lecture sur une paire inventee."""
    try:
        return Pair(pair_code)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"paire invalide : {pair_code}") from exc


@router.get("/routine/trading-day", summary="Journee logique et son statut")
async def trading_day(context: Context, trading_date: date | None = None) -> dict[str, Any]:
    return await _guarded("trading-day", context.trading_day(trading_date=trading_date))


@router.get("/routine/state", summary="Avancement de la machine de routine")
async def routine_state(context: Context, trading_date: date | None = None) -> dict[str, Any]:
    return await _guarded("routine-state", context.routine_state(trading_date=trading_date))


@router.get("/routine/phase", summary="Phase courante et timeline (heures de Paris)")
async def current_phase(context: Context, at: datetime | None = None) -> dict[str, Any]:
    """Timeline de la journee en heures de la place (PLAN section 18.2).

    Les heures viennent du `TradingCalendarService` : le frontend ne convertit
    rien, sans quoi un changement d'heure d'ete decalerait l'affichage sans
    decaler la journee reelle.
    """
    return await _guarded("phase", context.current_phase(at=at))


@router.get("/routine/morning-brief", summary="Morning Brief du jour")
async def morning_brief(context: Context, trading_date: date | None = None) -> dict[str, Any]:
    return await _guarded("morning-brief", context.morning_brief(trading_date=trading_date))


@router.get("/routine/driver", summary="Driver du jour")
async def driver(context: Context, trading_date: date | None = None) -> dict[str, Any]:
    return await _guarded("driver", context.driver(trading_date=trading_date))


@router.get("/routine/watchlist", summary="Watchlist verrouillee")
async def watchlist(context: Context, trading_date: date | None = None) -> dict[str, Any]:
    return await _guarded("watchlist", context.watchlist(trading_date=trading_date))


@router.get("/routine/plans", summary="Plans conditionnels du matin")
async def conditional_plans(context: Context, trading_date: date | None = None) -> dict[str, Any]:
    return await _guarded("plans", context.conditional_plans(trading_date=trading_date))


@router.get("/routine/blackouts/{pair_code}", summary="Fenetres de silence en cours")
async def blackouts(context: Context, pair_code: str, at: datetime | None = None) -> dict[str, Any]:
    return await _guarded("blackouts", context.blackouts(_pair(pair_code), at=at))


@router.get("/routine/flat-status", summary="Flat obligatoire : echeance et issue")
async def flat_status(context: Context, trading_date: date | None = None) -> dict[str, Any]:
    return await _guarded("flat-status", context.flat_status(trading_date=trading_date))


@router.get("/intraday/{pair_code}/map", summary="Carte des niveaux du jour")
async def intraday_map(
    context: Context, pair_code: str, trading_date: date | None = None
) -> dict[str, Any]:
    return await _guarded(
        "intraday-map", context.intraday_map(_pair(pair_code), trading_date=trading_date)
    )


@router.get("/intraday/{pair_code}/asia-range", summary="Range asiatique")
async def asia_range(
    context: Context, pair_code: str, trading_date: date | None = None
) -> dict[str, Any]:
    return await _guarded(
        "asia-range", context.asia_range(_pair(pair_code), trading_date=trading_date)
    )


@router.get("/intraday/{pair_code}/vwap", summary="VWAP de session et qualite de donnee")
async def session_vwap(
    context: Context, pair_code: str, trading_date: date | None = None
) -> dict[str, Any]:
    return await _guarded("vwap", context.session_vwap(_pair(pair_code), trading_date=trading_date))


@router.get("/post-news", summary="Plans post-news et reaction mesuree")
async def post_news(context: Context, trading_date: date | None = None) -> dict[str, Any]:
    return await _guarded("post-news", context.post_news(trading_date=trading_date))


@router.get("/risk/regulator", summary="Regulateur statistique de risque")
async def risk_regulator(context: Context, trading_date: date | None = None) -> dict[str, Any]:
    return await _guarded("risk-regulator", context.risk_regulator(trading_date=trading_date))


@router.get("/positions/time-stops", summary="Echeances des positions ouvertes")
async def time_stops(context: Context) -> dict[str, Any]:
    return await _guarded("time-stops", context.time_stops())


@router.get("/journal/daily", summary="Journal du soir : refus et revue de plan")
async def daily_journal(context: Context, trading_date: date | None = None) -> dict[str, Any]:
    return await _guarded("daily-journal", context.daily_journal(trading_date=trading_date))


@router.get("/journal/weekly", summary="Revue hebdomadaire du vendredi")
async def weekly_review(context: Context, week_start: date | None = None) -> dict[str, Any]:
    return await _guarded("weekly-review", context.weekly_review(week_start=week_start))


@router.get("/alerts", summary="Alertes critiques (evaluees sans Hermes)")
async def alerts(context: Context, at: datetime | None = None) -> dict[str, Any]:
    """Les huit alertes de PLAN section 18.3.

    « L'alerting ne depend pas d'Hermes » : cette route n'appelle aucun agent
    et n'attend aucun modele. Elle reste servie meme si toute la chaine
    d'analyse est a l'arret.
    """
    return await _guarded("alerts", context.alerts(at=at))


# ---------------------------------------------------------------------------
# Actions (PLAN section 117) — toutes auditees, aucune ne contourne un controle
# ---------------------------------------------------------------------------


@router.post("/control/pause", summary="Suspend les nouvelles analyses")
async def pause(context: Context, body: ActionRequest) -> ActionResult:
    return await _action(context, "pause", body, context.pause(body.reason))


@router.post("/control/resume", summary="Reprend les analyses")
async def resume(context: Context, body: ActionRequest) -> ActionResult:
    return await _action(context, "resume", body, context.resume(body.reason))


@router.post("/control/kill-switch", summary="Engage ou leve le kill switch")
async def kill_switch(context: Context, body: KillSwitchRequest) -> ActionResult:
    """Le Risk Engine reste souverain : le dashboard ne fait que demander.

    La levee exige la meme confirmation explicite que par l'API risk
    (RISK-021) — il n'existe pas de chemin plus court par la supervision.
    """
    return await _action(
        context,
        "kill-switch",
        body,
        context.kill_switch(
            engage=body.engage, reason=body.reason, confirm_release=body.confirm_release
        ),
    )


@router.post("/control/request-analysis", summary="Demande une analyse")
async def request_analysis(context: Context, body: AnalysisRequest) -> ActionResult:
    return await _action(
        context, "request-analysis", body, context.request_analysis(body.pair, body.reason)
    )


@router.post("/setups/{setup_id}/cancel", summary="Annule un setup suivi")
async def cancel_setup(context: Context, setup_id: UUID, body: ActionRequest) -> ActionResult:
    return await _action(context, "cancel-setup", body, context.cancel_setup(setup_id, body.reason))


@router.post("/positions/{position_id}/request-close", summary="Demande la cloture")
async def request_close(context: Context, position_id: UUID, body: ActionRequest) -> ActionResult:
    """Demande une cloture ; elle passe par Risk puis Gateway (PLAN section 98).

    Le dashboard n'a aucun acces broker : cette route produit la meme
    sequence qu'une decision `CLOSE` d'Hermes.
    """
    return await _action(
        context, "request-close", body, context.request_close(position_id, body.reason)
    )


@router.post("/control/force-no-trade-day", summary="Force la journee en NO_TRADE")
async def force_no_trade_day(context: Context, body: NoTradeDayRequest) -> ActionResult:
    """Interdit toute nouvelle entree pour la journee (PLAN section 18.4).

    Restrictive uniquement : elle ne ferme aucune position et ne remplace pas
    le kill switch, qui reste le seul mecanisme d'arret d'urgence.
    """
    return await _action(
        context,
        "force-no-trade-day",
        body,
        context.force_no_trade_day(body.reason, actor=body.actor, trading_date=body.trading_date),
    )


@router.post("/control/pause-session", summary="Suspend une session de marche")
async def pause_session(context: Context, body: SessionPauseRequest) -> ActionResult:
    return await _action(
        context,
        "pause-session",
        body,
        context.pause_session(body.session, body.reason, actor=body.actor),
    )


@router.post("/control/disable-pair", summary="Retire une paire du perimetre tradable")
async def disable_pair(context: Context, body: PairDisableRequest) -> ActionResult:
    return await _action(
        context,
        "disable-pair",
        body,
        context.disable_pair(body.pair, body.reason, actor=body.actor),
    )


@router.post("/control/acknowledge-incident", summary="Accuse reception d'un incident")
async def acknowledge_incident(context: Context, body: IncidentAckRequest) -> ActionResult:
    """Trace une lecture humaine (PLAN section 18.4). Ne leve aucun verrou."""
    return await _action(
        context,
        "acknowledge-incident",
        body,
        context.acknowledge_incident(body.incident_id, body.reason, actor=body.actor),
    )


async def _action(context: Any, action: str, body: ActionRequest, coroutine: Any) -> ActionResult:
    """Execute une action et l'audite systematiquement (PLAN section 117)."""
    at = utc_now()
    try:
        accepted, detail = await coroutine
    except Exception as exc:
        _logger.error(
            "action de supervision en echec",
            action=action,
            actor=body.actor,
            error_type=type(exc).__name__,
        )
        await _audit(context, action, body, accepted=False, detail=type(exc).__name__, at=at)
        raise HTTPException(
            status_code=503, detail=f"DEPENDENCY_UNAVAILABLE: {type(exc).__name__}"
        ) from exc

    await _audit(context, action, body, accepted=accepted, detail=detail, at=at)
    _logger.info(
        "action de supervision", action=action, actor=body.actor, accepted=accepted, detail=detail
    )
    return ActionResult(accepted=accepted, action=action, detail=detail, at=at)


async def _audit(
    context: Any,
    action: str,
    body: ActionRequest,
    *,
    accepted: bool,
    detail: str,
    at: datetime,
) -> None:
    audit = getattr(context, "audit", None)
    if audit is None:
        return
    await audit(
        action=action, actor=body.actor, reason=body.reason, accepted=accepted, detail=detail, at=at
    )


__all__ = [
    "ActionRequest",
    "ActionResult",
    "AnalysisRequest",
    "IncidentAckRequest",
    "KillSwitchRequest",
    "NoTradeDayRequest",
    "PairDisableRequest",
    "SessionPauseRequest",
    "router",
]
