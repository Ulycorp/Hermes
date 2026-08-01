"""Phase de la journee et session de marche (plan sections 3.5 et 3.6).

La phase est une **lecture de l'horloge**, pas un etat : elle se recalcule a
chaque appel et ne se persiste jamais. Ce qui se persiste est l'etat de la
machine de routine (`RoutineState`), qui peut diverger de la phase — et cette
divergence est precisement l'anomalie qu'on veut voir.

Ordre de resolution : les jalons de fin de journee (entry lock, flat) priment
sur les fenetres de la section 3.6, parce que le vendredi les avance de
plusieurs heures. Un vendredi a 18h00, la phase est `ENTRY_CLOSED` et non
`NY_AFTERNOON`, meme si la fenetre new-yorkaise est ouverte au calendrier
general.
"""

from datetime import date, datetime, timedelta

from domain.enums import TradingPhase, TradingSession
from engines.calendar.config import TradingCalendarConfig
from engines.calendar.trading_day import (
    at_local,
    entry_lock_at,
    flat_deadline_at,
    is_friday,
    is_trading_day,
    pre_flat_at,
    to_business_time,
    trading_day_id,
)

_ONE_DAY = timedelta(days=1)


def current_phase(at: datetime, *, config: TradingCalendarConfig) -> TradingPhase:
    """Phase de la journee a l'instant donne."""
    trading_date = trading_day_id(at, config=config)

    # Hors jour ouvre : le marche est ferme, aucune phase de routine.
    if not is_trading_day(trading_date, config=config):
        return TradingPhase.CLOSED

    # Les jalons de fin de journee priment : le vendredi les avance de
    # plusieurs heures, et une fenetre du calendrier general ne doit pas
    # rouvrir ce que l'entry lock a ferme.
    if at >= flat_deadline_at(trading_date, config=config):
        return TradingPhase.WEEKLY_REVIEW if is_friday(trading_date) else TradingPhase.JOURNAL
    if at >= pre_flat_at(trading_date, config=config):
        return TradingPhase.PRE_FLAT
    if at >= entry_lock_at(trading_date, config=config):
        return TradingPhase.ENTRY_CLOSED

    local = to_business_time(at, config=config).time()
    for window, phase in (
        (config.asia_sentinel, TradingPhase.ASIA_SENTINEL),
        (config.morning_brief, TradingPhase.MORNING_BRIEF),
        (config.london_preopen, TradingPhase.LONDON_PREOPEN),
        (config.london_prime, TradingPhase.LONDON_PRIME),
        (config.midday, TradingPhase.MIDDAY),
        (config.us_news, TradingPhase.US_NEWS_BLACKOUT),
        (config.london_ny_overlap, TradingPhase.LONDON_NY_OVERLAP),
        (config.ny_afternoon, TradingPhase.NY_AFTERNOON),
        (config.fomc_observation, TradingPhase.FOMC_OBSERVATION),
    ):
        if window.contains(local):
            return phase

    # Entre le reset (23h00) et la sentinelle (01h00) : la journee vient de
    # s'ouvrir, les verifications de sante tournent.
    return TradingPhase.RESET


def current_session(at: datetime, *, config: TradingCalendarConfig) -> TradingSession:
    """Session de marche, base des statistiques segmentees (section 17.4).

    Une session n'est pas une phase : l'overlap Londres/New York est une
    session a part entiere parce que c'est la que la liquidite est maximale,
    et « l'edge n'est pas uniforme » — les statistiques doivent pouvoir
    l'isoler pour decider de couper ce qui ne marche pas.

    La borne asiatique est l'**ouverture de Londres** (09h00), pas la fin de
    la sentinelle (07h00) : un trade ouvert a 08h30 sur `USD/JPY` appartient
    a la session asiatique, et le classer hors session lui donnerait une fin
    de session fausse, donc un time stop faux.

    L'overlap est teste avant Londres et New York : il recouvre volontairement
    les deux fenetres, et c'est lui qui doit gagner.
    """
    local = to_business_time(at, config=config).time()
    if local < config.europe_window.start:
        return TradingSession.ASIA
    if config.liquidity_overlap.contains(local):
        return TradingSession.OVERLAP
    if config.europe_window.contains(local):
        return TradingSession.LONDON
    if config.americas_window.contains(local):
        return TradingSession.NEW_YORK
    return TradingSession.OFF_SESSION


def session_end(at: datetime, *, config: TradingCalendarConfig) -> datetime:
    """Fin de la session en cours — borne du time stop (section 14.1).

    Sert a repondre a « le trade a-t-il encore une raison d'exister dans sa
    fenetre ? » : au-dela de la session qui a produit le setup, la these
    initiale ne tient plus.

    Hors session identifiee, ou si la fin calculee est deja passee, la borne
    retombe sur le flat obligatoire : jamais au-dela, jamais dans le passe.
    """
    trading_date = trading_day_id(at, config=config)
    flat = flat_deadline_at(trading_date, config=config)
    ends = {
        TradingSession.ASIA: config.europe_window.start,
        TradingSession.LONDON: config.liquidity_overlap.start,
        TradingSession.OVERLAP: config.liquidity_overlap.end,
        TradingSession.NEW_YORK: config.americas_window.end,
    }
    end = ends.get(current_session(at, config=config))
    if end is None:
        return flat
    candidate = at_local(trading_date, end, config=config)
    return min(candidate, flat) if candidate > at else flat


def phase_boundaries(
    trading_date: date, *, config: TradingCalendarConfig
) -> tuple[tuple[TradingPhase, datetime], ...]:
    """Jalons de la journee, en UTC, dans l'ordre chronologique.

    Le Scheduler s'en sert pour demander « le prochain instant ou quelque
    chose doit se produire » au lieu de poser un cron UTC fixe, qui derive
    d'une heure deux fois par an (section 13.4).
    """
    journal = TradingPhase.WEEKLY_REVIEW if is_friday(trading_date) else TradingPhase.JOURNAL
    milestones: tuple[tuple[TradingPhase, datetime], ...] = (
        (
            TradingPhase.RESET,
            at_local(trading_date - _ONE_DAY, config.trading_day_reset, config=config),
        ),
        (
            TradingPhase.ASIA_SENTINEL,
            at_local(trading_date, config.asia_sentinel.start, config=config),
        ),
        (
            TradingPhase.MORNING_BRIEF,
            at_local(trading_date, config.morning_brief.start, config=config),
        ),
        (
            TradingPhase.LONDON_PREOPEN,
            at_local(trading_date, config.london_preopen.start, config=config),
        ),
        (
            TradingPhase.LONDON_PRIME,
            at_local(trading_date, config.london_prime.start, config=config),
        ),
        (TradingPhase.MIDDAY, at_local(trading_date, config.midday.start, config=config)),
        (
            TradingPhase.US_NEWS_BLACKOUT,
            at_local(trading_date, config.us_news.start, config=config),
        ),
        (
            TradingPhase.LONDON_NY_OVERLAP,
            at_local(trading_date, config.london_ny_overlap.start, config=config),
        ),
        (
            TradingPhase.NY_AFTERNOON,
            at_local(trading_date, config.ny_afternoon.start, config=config),
        ),
        (
            TradingPhase.FOMC_OBSERVATION,
            at_local(trading_date, config.fomc_observation.start, config=config),
        ),
        (TradingPhase.ENTRY_CLOSED, entry_lock_at(trading_date, config=config)),
        (TradingPhase.PRE_FLAT, pre_flat_at(trading_date, config=config)),
        (TradingPhase.MANDATORY_FLAT, flat_deadline_at(trading_date, config=config)),
        (journal, flat_deadline_at(trading_date, config=config)),
    )
    return tuple(sorted(milestones, key=lambda item: item[1]))


def next_boundary(
    at: datetime, *, config: TradingCalendarConfig
) -> tuple[TradingPhase, datetime] | None:
    """Prochain jalon strictement posterieur a `at`, sur deux journees.

    Rend `None` seulement si la configuration ne produit aucun jalon futur,
    ce qui signalerait une configuration incoherente plutot qu'une fin de
    journee normale.
    """
    trading_date = trading_day_id(at, config=config)
    for day in (trading_date, trading_date + _ONE_DAY):
        for phase, moment in phase_boundaries(day, config=config):
            if moment > at:
                return (phase, moment)
    return None  # pragma: no cover - configuration degeneree


__all__ = [
    "current_phase",
    "current_session",
    "next_boundary",
    "phase_boundaries",
    "session_end",
]
