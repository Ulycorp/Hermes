"""Sessions de marche et etat d'ouverture (MASTER section 8.1).

`get_session` et `get_market_status` sont exiges par le document, mais
**aucun document metier ne definit les horaires**. Conformement a la regle
d'ambiguite (PLAN section 0 : identifier, rendre configurable, documenter, ne
pas optimiser seul), tout est ici : windows de session, ouverture et
fermeture hebdomadaires, jours feries. Les valeurs par defaut sont les
conventions usuelles du Forex, exprimees en UTC.

Deux limites assumees et tracees au backlog :

- **pas de DST** : Londres et New York se decalent d'une heure une partie de
  l'annee. Les fenetres par defaut sont fixes en UTC (P6-002) ;
- **aucun calendrier de jours feries** n'est fourni : la liste est vide par
  defaut, car un calendrier invente serait pire que pas de calendrier.

`liquidity_band` est une **description**, pas un verdict : le Gate 10
(« spread et liquidite acceptables ») reste arbitre par Hermes et le Risk
Engine, jamais par ce module.
"""

from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

_MINUTES_PER_WEEK = 7 * 24 * 60


class SessionName(StrEnum):
    """Sessions Forex usuelles."""

    SYDNEY = "SYDNEY"
    TOKYO = "TOKYO"
    LONDON = "LONDON"
    NEW_YORK = "NEW_YORK"


class LiquidityBand(StrEnum):
    """Classification indicative de la liquidite, derivee des sessions."""

    CLOSED = "CLOSED"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class SessionWindow(BaseModel):
    """Fenetre horaire UTC d'une session ; peut franchir minuit."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start: time
    end: time

    def contains(self, at: time) -> bool:
        if self.start <= self.end:
            return self.start <= at < self.end
        # Fenetre a cheval sur minuit (Sydney).
        return at >= self.start or at < self.end


#: Conventions usuelles, en UTC. Modifiables par configuration.
DEFAULT_SESSIONS: dict[SessionName, SessionWindow] = {
    SessionName.SYDNEY: SessionWindow(start=time(21, 0), end=time(6, 0)),
    SessionName.TOKYO: SessionWindow(start=time(0, 0), end=time(9, 0)),
    SessionName.LONDON: SessionWindow(start=time(7, 0), end=time(16, 0)),
    SessionName.NEW_YORK: SessionWindow(start=time(12, 0), end=time(21, 0)),
}


class MarketCalendarConfig(BaseModel):
    """Horaires de marche. Aucun de ces choix ne vient d'un document metier."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sessions: dict[SessionName, SessionWindow] = Field(default_factory=lambda: DEFAULT_SESSIONS)
    #: Sessions dont le chevauchement definit la liquidite haute.
    major_sessions: frozenset[SessionName] = frozenset({SessionName.LONDON, SessionName.NEW_YORK})
    #: Ouverture hebdomadaire : dimanche 21:00 UTC (lundi=0 ... dimanche=6).
    week_open_weekday: int = Field(default=6, ge=0, le=6)
    week_open_time: time = time(21, 0)
    #: Fermeture hebdomadaire : vendredi 21:00 UTC.
    week_close_weekday: int = Field(default=4, ge=0, le=6)
    week_close_time: time = time(21, 0)
    #: Jours de fermeture exceptionnelle. Vide par defaut : aucun calendrier
    #: n'est invente (P6-003).
    holidays: frozenset[date] = frozenset()
    #: Les fenetres sont fixes en UTC ; le decalage saisonnier n'est pas gere.
    dst_aware: bool = False

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not self.sessions:
            msg = "au moins une session doit etre definie"
            raise ValueError(msg)
        unknown = self.major_sessions - set(self.sessions)
        if unknown:
            names = ", ".join(sorted(session.value for session in unknown))
            msg = f"sessions majeures inconnues : {names}"
            raise ValueError(msg)
        if self.dst_aware:
            msg = "le decalage saisonnier n'est pas implemente (backlog P6-002)"
            raise ValueError(msg)
        return self

    @property
    def open_minute(self) -> int:
        return _minute_of_week(self.week_open_weekday, self.week_open_time)

    @property
    def close_minute(self) -> int:
        return _minute_of_week(self.week_close_weekday, self.week_close_time)


DEFAULT_CALENDAR = MarketCalendarConfig()


def _minute_of_week(weekday: int, at: time) -> int:
    return weekday * 24 * 60 + at.hour * 60 + at.minute


def active_sessions(at: datetime, *, config: MarketCalendarConfig) -> tuple[SessionName, ...]:
    """Sessions ouvertes a cet instant, hors etat du marche."""
    moment = at.astimezone(UTC).time()
    return tuple(
        name
        for name in SessionName
        if name in config.sessions and config.sessions[name].contains(moment)
    )


def is_open(at: datetime, *, config: MarketCalendarConfig) -> bool:
    """Le marche est-il ouvert a cet instant."""
    moment = at.astimezone(UTC)
    if moment.date() in config.holidays:
        return False
    current = _minute_of_week(moment.weekday(), moment.time())
    opening, closing = config.open_minute, config.close_minute
    if opening < closing:
        return opening <= current < closing
    # Semaine a cheval sur le week-end : ouverture dimanche, fermeture vendredi.
    return current >= opening or current < closing


def liquidity_band(at: datetime, *, config: MarketCalendarConfig) -> LiquidityBand:
    """Classification indicative — jamais un verdict de trading."""
    if not is_open(at, config=config):
        return LiquidityBand.CLOSED
    majors = [name for name in active_sessions(at, config=config) if name in config.major_sessions]
    if len(majors) >= 2:
        return LiquidityBand.HIGH
    if len(majors) == 1:
        return LiquidityBand.MEDIUM
    return LiquidityBand.LOW


def _candidate_transitions(at: datetime, *, config: MarketCalendarConfig) -> list[datetime]:
    """Instants ou l'etat d'ouverture peut changer dans les 10 jours.

    Bornes hebdomadaires **et** minuits (les jours feries basculent a minuit).
    Enumerer les candidats evite un balayage minute par minute tout en restant
    exact.
    """
    start = at.astimezone(UTC)
    candidates: list[datetime] = []
    for offset in range(11):
        day = (start + timedelta(days=offset)).date()
        candidates.append(datetime.combine(day, time(0, 0), tzinfo=UTC))
        if day.weekday() == config.week_open_weekday:
            candidates.append(datetime.combine(day, config.week_open_time, tzinfo=UTC))
        if day.weekday() == config.week_close_weekday:
            candidates.append(datetime.combine(day, config.week_close_time, tzinfo=UTC))
    return sorted({moment for moment in candidates if moment > start})


def next_transition(at: datetime, *, config: MarketCalendarConfig) -> datetime | None:
    """Prochain basculement ouvert/ferme, ou None au-dela de l'horizon."""
    current = is_open(at, config=config)
    for moment in _candidate_transitions(at, config=config):
        if is_open(moment, config=config) != current:
            return moment
    return None
