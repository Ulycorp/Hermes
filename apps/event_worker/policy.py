"""Politique de routage des evenements (MASTER section 14, PLAN section 92).

    « event -> routing policy -> Hermes wake request. »
    « SPREAD_ABNORMAL peut ne pas necessiter Hermes si le Risk Engine peut
      bloquer automatiquement. » (PLAN section 92)

La politique est une **table de donnees**, pas une cascade de `if` : elle se
lit, se teste exhaustivement, et une regle qui change devient un diff.

Cinq issues (MASTER section 14) :

| Politique | Effet |
|---|---|
| `IGNORE` | l'evenement est trace, rien d'autre |
| `UPDATE_STATE` | transition deterministe (compteurs de risque, setup) |
| `DETERMINISTIC_CHECK` | verification par du code (reconciliation, spread) |
| `WAKE_HERMES` | reveil d'un cycle d'analyse |
| `KILL_SWITCH` | arret des nouveaux ordres, sans LLM |

Deux principes de securite gouvernent cette table :

- **reveiller Hermes coute cher et n'est jamais une securite** : tout ce
  qu'un controle deterministe peut trancher ne reveille personne
  (invariant 3). `SPREAD_ABNORMAL` en est l'exemple du document ;
- **le kill switch ne passe jamais par un LLM** (invariant 11) : une donnee
  incoherente ou une exposition inconnue l'engagent directement.

`BROKER_DISCONNECTED` merite un mot : FONCTIONNEMENT section 38 le traite en
« no new trade », pas en kill switch. Il declenche donc un controle
deterministe (reconciliation), qui engagera le kill switch **s'il constate un
ecart** — un incident technique ne doit pas pouvoir provoquer une
liquidation (invariant 11).
"""

from enum import StrEnum

from domain.enums import EventPolicy, EventType


class DeterministicCheck(StrEnum):
    """Controles deterministes declenchables par un evenement."""

    RECONCILE_BROKER = "RECONCILE_BROKER"
    REFRESH_RISK_STATE = "REFRESH_RISK_STATE"
    EVALUATE_SPREAD = "EVALUATE_SPREAD"
    EXPIRE_SETUP = "EXPIRE_SETUP"


#: Politique par type d'evenement. Le dictionnaire est **exhaustif** : un
#: test verifie qu'aucun `EventType` n'en est absent, pour qu'ajouter un
#: evenement sans decider de son routage casse la CI.
ROUTING: dict[EventType, EventPolicy] = {
    # --- Marche : ces evenements motivent une reanalyse ciblee -------------
    EventType.PRICE_ZONE_ENTERED: EventPolicy.WAKE_HERMES,
    EventType.ZONE_BROKEN: EventPolicy.WAKE_HERMES,
    EventType.RETEST_DETECTED: EventPolicy.WAKE_HERMES,
    # Une cloture H1 ne justifie un reveil que si une condition l'attendait ;
    # le Watcher n'emet cet evenement que dans ce cas.
    EventType.CANDLE_H1_CLOSED: EventPolicy.WAKE_HERMES,
    EventType.CANDLE_H4_CLOSED: EventPolicy.WAKE_HERMES,
    EventType.CANDLE_D1_CLOSED: EventPolicy.WAKE_HERMES,
    # Contexte : informatif tant qu'aucune condition ne le surveille.
    EventType.BOLLINGER_SQUEEZE: EventPolicy.IGNORE,
    EventType.VOLATILITY_SPIKE: EventPolicy.WAKE_HERMES,
    # --- Macro ------------------------------------------------------------
    EventType.MACRO_RELEASE: EventPolicy.WAKE_HERMES,
    EventType.CENTRAL_BANK_EVENT: EventPolicy.WAKE_HERMES,
    # --- Cycle de vie d'un ordre : transitions deterministes ---------------
    # Aucun LLM : le Gateway a deja tout enregistre, le worker synchronise
    # les compteurs de risque (invariant 3).
    EventType.ORDER_FILLED: EventPolicy.UPDATE_STATE,
    EventType.STOP_HIT: EventPolicy.UPDATE_STATE,
    EventType.TP_HIT: EventPolicy.UPDATE_STATE,
    EventType.POSITION_CLOSED: EventPolicy.UPDATE_STATE,
    # --- Anomalies --------------------------------------------------------
    # Le Risk Engine tranche le spread : reveiller Hermes n'ajouterait rien
    # (PLAN section 92, exemple explicite du document).
    EventType.SPREAD_ABNORMAL: EventPolicy.DETERMINISTIC_CHECK,
    EventType.SETUP_EXPIRED: EventPolicy.DETERMINISTIC_CHECK,
    # Incident technique : reconciliation, pas liquidation (invariant 11).
    EventType.BROKER_DISCONNECTED: EventPolicy.DETERMINISTIC_CHECK,
    # Donnees incoherentes : aucune decision ne peut s'y fonder.
    EventType.DATA_FEED_FAILURE: EventPolicy.KILL_SWITCH,
    # Le Risk Engine a deja verrouille ; le worker ne fait que le refleter.
    EventType.RISK_LIMIT_REACHED: EventPolicy.UPDATE_STATE,
}

#: Controle deterministe associe, quand la politique en demande un.
CHECKS: dict[EventType, DeterministicCheck] = {
    EventType.SPREAD_ABNORMAL: DeterministicCheck.EVALUATE_SPREAD,
    EventType.SETUP_EXPIRED: DeterministicCheck.EXPIRE_SETUP,
    EventType.BROKER_DISCONNECTED: DeterministicCheck.RECONCILE_BROKER,
}

#: Evenements qui ne doivent jamais reveiller un LLM, quelle que soit la
#: configuration : ils portent une securite, et une securite qui depend d'un
#: modele n'en est pas une (invariants 3 et 11).
NEVER_WAKE_HERMES: frozenset[EventType] = frozenset(
    {
        EventType.DATA_FEED_FAILURE,
        EventType.BROKER_DISCONNECTED,
        EventType.SPREAD_ABNORMAL,
        EventType.RISK_LIMIT_REACHED,
    }
)


def route(event_type: EventType) -> EventPolicy:
    """Politique applicable ; KeyError si l'evenement n'a pas ete route."""
    return ROUTING[event_type]


def check_for(event_type: EventType) -> DeterministicCheck | None:
    return CHECKS.get(event_type)


__all__ = [
    "CHECKS",
    "NEVER_WAKE_HERMES",
    "ROUTING",
    "DeterministicCheck",
    "check_for",
    "route",
]
