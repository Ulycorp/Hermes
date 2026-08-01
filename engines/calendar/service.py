"""Source de verite temporelle unique (plan section 3.2).

    « Aucun autre service ne calcule ses propres horaires Paris. »
    (critere de fin, section 3.10)

`TradingCalendarService` est une facade **sans etat et sans horloge murale** :
tout instant est un parametre. Hermes, le Risk Engine, le Watcher, le
Scheduler, le Flat Manager et l'Execution Gateway l'interrogent tous ; aucun
ne refait le calcul. C'est ce qui garantit qu'un changement d'heure d'ete
deplace la journee de trading partout en meme temps, ou nulle part.

Le service ne decide rien : il repond « la fenetre est ouverte », jamais
« ce trade est autorise ». L'arbitrage appartient au Risk Engine, et la
decision a Hermes.
"""

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta

from domain.enums import NoTradeReason, TradingPhase, TradingSession
from domain.models import Pair, TradingGateEvaluation
from engines.calendar.blackouts import (
    BlackoutWindow,
    ScheduledEvent,
    active_blackouts,
    next_blackout,
)
from engines.calendar.config import DEFAULT_CALENDAR_CONFIG, TradingCalendarConfig
from engines.calendar.phases import (
    current_phase,
    current_session,
    next_boundary,
    phase_boundaries,
    session_end,
)
from engines.calendar.trading_day import (
    asia_range_bounds,
    at_local,
    entry_lock_at,
    flat_deadline_at,
    is_friday,
    is_trading_day,
    pre_flat_at,
    previous_trading_day,
    to_business_time,
    trading_day_bounds,
    trading_day_id,
)
from engines.calendar.windows import (
    allowed_entry_windows,
    is_within_entry_window,
    next_window_open,
)


class TradingCalendarService:
    """Facade temporelle partagee. Immuable, deterministe, sans I/O."""

    def __init__(self, config: TradingCalendarConfig | None = None) -> None:
        self._config = config or DEFAULT_CALENDAR_CONFIG

    @property
    def config(self) -> TradingCalendarConfig:
        return self._config

    # -- Journee logique -------------------------------------------------

    def trading_day_id(self, at: datetime) -> date:
        """Journee logique contenant cet instant (23h00 -> 22h59:59 Paris)."""
        return trading_day_id(at, config=self._config)

    def trading_day_bounds(self, trading_date: date) -> tuple[datetime, datetime]:
        return trading_day_bounds(trading_date, config=self._config)

    def previous_trading_day(self, trading_date: date) -> date:
        """Journee ouvree precedente : le PDH/PDL du lundi vient du vendredi."""
        return previous_trading_day(trading_date, config=self._config)

    def is_trading_day(self, trading_date: date) -> bool:
        return is_trading_day(trading_date, config=self._config)

    def is_friday_rule_active(self, at: datetime) -> bool:
        """Vendredi : entry lock a 17h00, flat a 21h00, risque reduit d'un cran."""
        return is_friday(self.trading_day_id(at))

    # -- Heure locale ----------------------------------------------------

    def business_datetime(self, at: datetime) -> datetime:
        """Instant en heure de la place. Le seul chemin autorise vers Paris."""
        return to_business_time(at, config=self._config)

    def at_local(self, day: date, moment: time) -> datetime:
        """Instant UTC d'une heure locale : le seul convertisseur autorise."""
        return at_local(day, moment, config=self._config)

    # -- Phases et sessions ----------------------------------------------

    def current_phase(self, at: datetime) -> TradingPhase:
        return current_phase(at, config=self._config)

    def current_session(self, at: datetime) -> TradingSession:
        return current_session(at, config=self._config)

    def session_end(self, at: datetime) -> datetime:
        return session_end(at, config=self._config)

    def phase_boundaries(self, trading_date: date) -> tuple[tuple[TradingPhase, datetime], ...]:
        return phase_boundaries(trading_date, config=self._config)

    def next_boundary(self, at: datetime) -> tuple[TradingPhase, datetime] | None:
        """Prochain jalon : le Scheduler dort jusque-la au lieu de sonder."""
        return next_boundary(at, config=self._config)

    # -- Jalons de fin de journee ----------------------------------------

    def entry_lock(self, trading_date: date) -> datetime:
        return entry_lock_at(trading_date, config=self._config)

    def pre_flat(self, trading_date: date) -> datetime:
        return pre_flat_at(trading_date, config=self._config)

    def flat_deadline(self, trading_date: date) -> datetime:
        return flat_deadline_at(trading_date, config=self._config)

    def asia_range_bounds(self, trading_date: date) -> tuple[datetime, datetime]:
        return asia_range_bounds(trading_date, config=self._config)

    # -- Fenetres par paire ----------------------------------------------

    def allowed_entry_windows(
        self, pair: Pair, trading_date: date
    ) -> tuple[tuple[datetime, datetime], ...]:
        return allowed_entry_windows(pair, trading_date, config=self._config)

    def blackouts_for(
        self, pair: Pair, at: datetime, events: Sequence[ScheduledEvent]
    ) -> tuple[BlackoutWindow, ...]:
        return active_blackouts(pair, at, events, config=self._config)

    # -- Verdict horaire complet -----------------------------------------

    def evaluate_entry_time(
        self,
        pair: Pair,
        at: datetime,
        *,
        events: Sequence[ScheduledEvent] = (),
        min_seconds_before_flat: int = 0,
    ) -> TradingGateEvaluation:
        """Verdict deterministe sur l'horaire d'une entree.

        Quatre motifs de refus, tous horaires :

        - `WINDOW_CLOSED` : phase fermee, hors fenetre de la paire, apres
          l'entry lock, ou jour non ouvre ;
        - `BLACKOUT` : publication en cours de fenetre sur l'une des deux
          devises — hard gate, « meme si le setup est parfait » ;
        - `TIME_TO_FLAT_INSUFFICIENT` : il ne reste pas assez de temps pour
          que le trade vive dans sa fenetre avant la fermeture obligatoire.

        Tout le reste (watchlist, tier, veto, R/R, regulateur) appartient au
        Risk Engine : ce verdict ne juge que l'horloge.
        """
        trading_date = self.trading_day_id(at)
        phase = self.current_phase(at)
        session = self.current_session(at)
        lock = self.entry_lock(trading_date)
        flat = self.flat_deadline(trading_date)
        reasons: list[NoTradeReason] = []

        window_open = (
            self.is_trading_day(trading_date)
            and phase.allows_new_entries
            and is_within_entry_window(pair, at, config=self._config)
        )
        if not window_open:
            reasons.append(NoTradeReason.WINDOW_CLOSED)

        blackouts = self.blackouts_for(pair, at, events)
        if blackouts:
            reasons.append(NoTradeReason.BLACKOUT)

        remaining_to_flat = max(0, int((flat - at).total_seconds()))
        if remaining_to_flat < min_seconds_before_flat:
            reasons.append(NoTradeReason.TIME_TO_FLAT_INSUFFICIENT)

        upcoming = next_blackout(pair, at, events, config=self._config)
        return TradingGateEvaluation(
            pair=pair,
            at=at,
            trading_date=trading_date,
            phase=phase,
            session=session,
            allowed=not reasons,
            reasons=tuple(reasons),
            seconds_to_entry_lock=max(0, int((lock - at).total_seconds())),
            seconds_to_flat=remaining_to_flat,
            blackout_ends_at=max(w.ends_at for w in blackouts) if blackouts else None,
            next_window_opens_at=(
                next_window_open(pair, at, config=self._config)
                if NoTradeReason.WINDOW_CLOSED in reasons
                else (upcoming.starts_at if upcoming else None)
            ),
            calendar_fingerprint=self._config.fingerprint(),
        )

    # -- Time stop -------------------------------------------------------

    def time_stop_deadline(self, opened_at: datetime) -> datetime:
        """Echeance effective d'une position ouverte a cet instant.

        `min(ouverture + duree max, fin de session, flat obligatoire)` — le
        flat n'est jamais depassable (section 14.2 : « aucune prolongation
        au-dela du flat »).
        """
        trading_date = self.trading_day_id(opened_at)
        return min(
            opened_at + timedelta(hours=self._config.max_holding_hours),
            self.session_end(opened_at),
            self.flat_deadline(trading_date),
        )


__all__ = ["TradingCalendarService"]
