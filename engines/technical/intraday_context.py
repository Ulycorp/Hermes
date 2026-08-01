"""Contexte d'execution intraday (plan d'enrichissement sections 8.3 a 8.5).

Trois responsabilites, toutes deterministes :

1. **Distance au stop en ATR(H1)** (section 8.5). Le filtre ne raisonne plus
   sur l'ATR du timeframe d'analyse mais sur celui de H1, parce que la
   journee se joue en H1 : un stop mesure sur du Daily paraitrait raisonnable
   la ou il consomme toute la respiration de la seance.
2. **Pression temporelle** (section 8.4). Les compteurs viennent du
   `TradingCalendarService` et de lui seul : aucun horaire de Paris n'est
   recalcule ici (critere de fin de la section 3.10).
3. **Pouvoir de M15** (section 8.3), rendu executable. M15 ameliore
   l'execution d'une these etablie plus haut ; il ne la fabrique pas.

Aucune horloge murale : l'instant est toujours un parametre.
"""

from datetime import datetime
from decimal import Decimal

from domain.clock import ensure_utc
from domain.enums import NoTradeReason
from domain.models.common import Price
from domain.models.technical import StopDistanceStatus, StopDistanceVerdict, TimePressure
from engines.calendar import TradingCalendarService
from engines.technical.config import (
    M15_ALLOWED_CAPABILITIES,
    M15_CAPABILITIES,
    M15Capability,
    StopDistanceConfig,
)
from engines.technical.versions import algorithm_version

_VERSION = algorithm_version("intraday_context")


def evaluate_stop_distance(
    *,
    entry: Price,
    stop: Price,
    atr_h1: Decimal,
    config: StopDistanceConfig,
) -> StopDistanceVerdict:
    """Compare la distance au stop a l'ATR(H1) (section 8.5).

    Regle du document : au-dela du seuil (2,5 a 3 ATR H1), c'est `WAIT` — pas
    `NO_TRADE`. La these peut rester bonne ; c'est l'endroit qui est mauvais,
    et un meilleur point d'entree la rendrait executable.

    Le refus est strict (`>`), afin qu'une distance exactement egale au seuil
    reste acceptee : le seuil est une borne d'acceptation, pas de rejet.

    Raises:
        ValueError: si `atr_h1` n'est pas strictement positif. Un ATR nul ou
            negatif n'est pas un etat de marche, c'est une donnee invalide :
            l'absence d'ATR se traite chez l'appelant, qui degrade l'analyse
            au lieu de comparer a un denominateur faux.
    """
    if atr_h1 <= 0:
        msg = f"ATR(H1) invalide pour le filtre de stop : {atr_h1}"
        raise ValueError(msg)

    distance = entry.distance_to(stop)
    multiple = distance / atr_h1
    too_far = multiple > config.max_stop_atr_h1

    verdict: StopDistanceStatus = "WAIT" if too_far else "ACCEPTABLE"
    return StopDistanceVerdict(
        verdict=verdict,
        distance=distance,
        atr_h1=atr_h1,
        atr_multiple=multiple,
        threshold_atr=config.max_stop_atr_h1,
        reasons=(NoTradeReason.STOP_TOO_LARGE,) if too_far else (),
        algorithm_version=_VERSION,
    )


def time_pressure(*, at: datetime, calendar: TradingCalendarService) -> TimePressure:
    """Temps restant avant l'entry lock et le flat obligatoire (section 8.4).

    Les deux compteurs sont bornes a zero, comme ceux de
    `TradingGateEvaluation` : un temps restant negatif n'existe pas, le jalon
    est simplement franchi. Les drapeaux disent lequel des deux cas produit un
    zero — sans eux, « plus une seconde » et « depuis deux heures » seraient
    indiscernables.
    """
    moment = ensure_utc(at)
    trading_date = calendar.trading_day_id(moment)
    lock = calendar.entry_lock(trading_date)
    flat = calendar.flat_deadline(trading_date)

    return TimePressure(
        at=moment,
        trading_date=trading_date,
        seconds_to_entry_lock=max(0, int((lock - moment).total_seconds())),
        seconds_to_flat=max(0, int((flat - moment).total_seconds())),
        entry_lock_reached=moment >= lock,
        flat_reached=moment >= flat,
    )


def m15_is_allowed_to(action: M15Capability) -> bool:
    """Le M15 a-t-il le droit de faire cela ? (section 8.3).

    Traduction executable d'une regle que le document enonce en prose. M15
    peut confirmer un reclaim ou un retest, ameliorer le prix d'entree,
    reduire la distance au stop, detecter la fin d'un pullback. Il ne peut ni
    renverser H1/H4, ni creer un trade contre le driver, ni justifier un stop
    artificiel, ni contourner une zone Daily/Weekly.

    Raises:
        ValueError: si l'intention n'est pas arbitree. Le vocabulaire est
            exhaustif par construction ; une intention inconnue est un trou
            dans la regle, pas une permission tacite.
    """
    if action not in M15_CAPABILITIES:
        msg = f"pouvoir M15 inconnu : {action}"
        raise ValueError(msg)
    return action in M15_ALLOWED_CAPABILITIES


def require_m15_allowed(action: M15Capability) -> None:
    """Garde-fou : leve si M15 est sollicite au-dela de son role.

    A appeler la ou un composant s'appuie sur M15 pour faire avancer une
    these. `m15_is_allowed_to` sert a decider ; celle-ci sert a interdire.

    Raises:
        ValueError: si l'intention est interdite ou inconnue.
    """
    if not m15_is_allowed_to(action):
        msg = (
            f"M15 ne peut pas {action} : un timeframe d'execution ameliore "
            "l'entree, il ne modifie jamais la these (TECH-002)"
        )
        raise ValueError(msg)
