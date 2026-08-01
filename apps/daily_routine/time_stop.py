"""Time stop des positions intraday (plan sections 14.1 et 14.2).

    « Un trade day trading qui n'a pas marche dans sa fenetre n'a plus de
      raison d'exister. »

L'echeance effective est le minimum de trois bornes — duree maximale de
detention, fin de la session du setup, flat obligatoire — et le calcul
appartient au calendrier (`time_stop_deadline`). Rien n'est recalcule ici :
un service qui refait ses propres horaires de Paris finit par diverger de
celui qui fait autorite (critere de fin de la section 3.10).

Deux regles de fond, toutes deux issues du document :

- **la these doit tenir, pas seulement le prix.** A l'echeance, la question
  est « le trade a-t-il encore une raison d'exister dans sa fenetre ? ». La
  reponse par defaut, si elle ne tient plus, est `CLOSE` ;
- **aucune prolongation au-dela du flat** (ROUTINE-021). Une these toujours
  valable peut repousser la sortie jusqu'au flat obligatoire, jamais
  au-dela : passe cette borne, le verdict est `FORCED_BY_FLAT`, quelle que
  soit la conviction.

Une these non confirmee n'est pas une these confirmee : `still_valid=None`
vaut `CLOSE`. C'est l'application locale de la discipline du depot — une
information absente ne devient jamais une valeur favorable.
"""

from datetime import datetime, timedelta

from domain.enums import TimeStopVerdict, TradingSession
from domain.models import Position, TimeStopPolicy
from engines.calendar import TradingCalendarService
from infrastructure.logging import get_logger

_logger = get_logger("daily-routine.time-stop")


def build_time_stop_policy(
    position: Position,
    *,
    calendar: TradingCalendarService,
    session: TradingSession | None = None,
) -> TimeStopPolicy | None:
    """Echeance d'une position ouverte (section 14.1).

    Rend `None` pour une position sans instant d'ouverture : sans `opened_at`
    il n'y a ni duree de detention ni session de setup, et fabriquer une
    echeance a partir de l'heure courante daterait le trade de maintenant.
    Le cas remonte a l'appelant plutot que d'etre comble.

    `session` est la session qui a produit le setup. Quand elle n'est pas
    fournie, elle est **lue sur l'instant d'ouverture**, jamais sur l'instant
    de la revue : un trade ouvert a 10h00 appartient a Londres, meme relu a
    21h30.
    """
    opened_at = position.opened_at
    if opened_at is None:
        return None

    trading_date = calendar.trading_day_id(opened_at)
    setup_session = session or calendar.current_session(opened_at)
    max_holding = opened_at + timedelta(hours=calendar.config.max_holding_hours)
    return TimeStopPolicy(
        position_id=position.id,
        opened_at=opened_at,
        setup_session=setup_session,
        session_end_at=calendar.session_end(opened_at),
        max_holding_deadline=max_holding,
        mandatory_flat_deadline=calendar.flat_deadline(trading_date),
    )


def review_time_stop(
    policy: TimeStopPolicy,
    *,
    at: datetime,
    still_valid: bool | None = None,
) -> TimeStopVerdict:
    """Verdict a l'instant `at` (section 14.2).

    Trois issues seulement :

    - `FORCED_BY_FLAT` : le flat obligatoire est atteint. Aucun argument ne
      passe cette borne (ROUTINE-021) ;
    - `KEEP` : soit l'echeance n'est pas encore atteinte, soit Hermes a
      confirme que la these tient toujours — la position vit alors jusqu'au
      flat au plus tard ;
    - `CLOSE` : l'echeance est atteinte et rien ne confirme la these.
    """
    if at >= policy.mandatory_flat_deadline:
        return TimeStopVerdict.FORCED_BY_FLAT
    if not policy.is_expired(at):
        return TimeStopVerdict.KEEP
    if still_valid is True:
        _logger.info(
            "time stop prolonge jusqu'au flat",
            position_id=str(policy.position_id),
            flat_deadline=policy.mandatory_flat_deadline.isoformat(),
        )
        return TimeStopVerdict.KEEP
    _logger.info(
        "time stop echu sans these confirmee",
        position_id=str(policy.position_id),
        deadline=policy.effective_deadline.isoformat(),
        confirmed=still_valid is not None,
    )
    return TimeStopVerdict.CLOSE


__all__ = ["build_time_stop_policy", "review_time_stop"]
