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

Les vingt-neuf evenements de la routine quotidienne (plan sections 13.1 et
13.2) obeissent aux memes deux principes, avec trois consequences directes :

- **un jalon horaire n'est pas une question** : franchir 09h00 fait avancer
  une machine d'etat, cela ne demande l'avis de personne. Les jalons sont
  donc `UPDATE_STATE`, sauf ceux qui portent une contrainte executable
  (entry lock, flat, blackout US, reset) qui sont `DETERMINISTIC_CHECK` ;
- **`MACRO_RELEASED` n'est jamais un reveil** : « Hermes ne trade jamais le
  spike » (section 10.1). La publication ouvre une observation deterministe ;
  c'est `POST_NEWS_OBSERVATION_COMPLETED`, apres la digestion, qui rapporte
  la reaction a Hermes ;
- **un evenement de niveau reveille Hermes** parce que le Watcher ne l'emet
  que si une `WatchCondition` active le surveillait (section 13.5). Sans
  condition, aucun evenement : la selectivite est dans l'emission, pas dans
  le routage.
"""

from enum import StrEnum

from domain.enums import EventPolicy, EventType


class DeterministicCheck(StrEnum):
    """Controles deterministes declenchables par un evenement."""

    RECONCILE_BROKER = "RECONCILE_BROKER"
    REFRESH_RISK_STATE = "REFRESH_RISK_STATE"
    EVALUATE_SPREAD = "EVALUATE_SPREAD"
    EXPIRE_SETUP = "EXPIRE_SETUP"
    ENFORCE_NEWS_BLACKOUT = "ENFORCE_NEWS_BLACKOUT"
    OBSERVE_POST_NEWS = "OBSERVE_POST_NEWS"
    ENFORCE_ENTRY_LOCK = "ENFORCE_ENTRY_LOCK"
    EXECUTE_MANDATORY_FLAT = "EXECUTE_MANDATORY_FLAT"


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
    # --- Jalons temporels de la routine (plan section 13.1) ---------------
    # Le reset est paresseux et atomique cote Risk Engine (RISK-028) : relire
    # l'etat suffit a provoquer la bascule de journee logique.
    EventType.TRADING_DAY_RESET: EventPolicy.DETERMINISTIC_CHECK,
    # La sentinelle asiatique observe ; elle ne trade pas (section 12.4).
    EventType.ASIA_SENTINEL_STARTED: EventPolicy.UPDATE_STATE,
    # Seule exception de la nuit : BoJ, RBA, RBNZ, donnees australiennes, PMI
    # chinois, intervention, mouvement exceptionnel. La liste est fermee, et
    # c'est la sentinelle qui la tient — le routage la croit sur parole.
    EventType.ASIA_EVENT_DETECTED: EventPolicy.WAKE_HERMES,
    # Le range devient utilisable a 08h00 : fait deterministe, pas question.
    EventType.ASIA_RANGE_FINALIZED: EventPolicy.UPDATE_STATE,
    # Le brief est une production d'Hermes (section 7.2) : personne d'autre
    # ne peut l'ecrire, donc l'echeance le reveille.
    EventType.MORNING_BRIEF_DUE: EventPolicy.WAKE_HERMES,
    EventType.MORNING_BRIEF_COMPLETED: EventPolicy.UPDATE_STATE,
    # Le verrou de watchlist est une transition, pas une deliberation : une
    # fois pose, plus aucune paire n'entre dans la journee (section 7.6).
    EventType.WATCHLIST_LOCKED: EventPolicy.UPDATE_STATE,
    EventType.LONDON_PREOPEN_STARTED: EventPolicy.UPDATE_STATE,
    EventType.LONDON_PRIME_STARTED: EventPolicy.UPDATE_STATE,
    EventType.MIDDAY_STARTED: EventPolicy.UPDATE_STATE,
    # Le blackout US est un hard gate horaire : il se pose sans avis.
    EventType.US_BLACKOUT_STARTED: EventPolicy.DETERMINISTIC_CHECK,
    # « Hermes ne trade jamais le spike » : la publication ouvre une periode
    # d'observation, elle ne declenche aucune analyse (section 10.4).
    EventType.MACRO_RELEASED: EventPolicy.DETERMINISTIC_CHECK,
    # Fin de l'observation : la reaction est mesuree, la lire appartient a
    # Hermes (section 10.5) — c'est ici, et pas au spike, qu'il se reveille.
    EventType.POST_NEWS_OBSERVATION_COMPLETED: EventPolicy.WAKE_HERMES,
    EventType.OVERLAP_STARTED: EventPolicy.UPDATE_STATE,
    # Entry lock : le Risk Engine et le Gateway refusent deja toute nouvelle
    # ouverture (section 12.13). Reveiller Hermes ne changerait rien.
    EventType.ENTRY_LOCK_REACHED: EventPolicy.DETERMINISTIC_CHECK,
    # « Le trade a-t-il encore une raison d'exister dans sa fenetre ? » est
    # une question de these, donc une question pour Hermes (section 14.2).
    EventType.TIME_STOP_REVIEW_DUE: EventPolicy.WAKE_HERMES,
    # Le flat ne demande l'avis de personne : a l'echeance, tout est ferme.
    EventType.MANDATORY_FLAT_DUE: EventPolicy.DETERMINISTIC_CHECK,
    # Journal et revue hebdomadaire sont des productions d'Hermes : brief
    # contre realite, statistiques, decisions (sections 12.15 et 17.5).
    EventType.DAILY_JOURNAL_DUE: EventPolicy.WAKE_HERMES,
    EventType.WEEKLY_REVIEW_DUE: EventPolicy.WAKE_HERMES,
    # --- Evenements de niveau intraday (plan section 13.2) ----------------
    # Tous reveillent Hermes, et c'est sans danger : le Watcher ne les emet
    # que sur une `WatchCondition` active, c'est-a-dire sur un setup deja
    # surveille (section 13.5). Un niveau touche sans plan reste invisible.
    EventType.PDH_TOUCHED: EventPolicy.WAKE_HERMES,
    EventType.PDL_TOUCHED: EventPolicy.WAKE_HERMES,
    EventType.ASIA_HIGH_SWEPT: EventPolicy.WAKE_HERMES,
    EventType.ASIA_LOW_SWEPT: EventPolicy.WAKE_HERMES,
    EventType.ASIA_RANGE_BROKEN: EventPolicy.WAKE_HERMES,
    EventType.ASIA_RANGE_RECLAIMED: EventPolicy.WAKE_HERMES,
    EventType.SESSION_VWAP_TOUCHED: EventPolicy.WAKE_HERMES,
    EventType.POST_NEWS_LEVEL_RETESTED: EventPolicy.WAKE_HERMES,
    EventType.SESSION_HIGH_BROKEN: EventPolicy.WAKE_HERMES,
    EventType.SESSION_LOW_BROKEN: EventPolicy.WAKE_HERMES,
}

#: Controle deterministe associe, quand la politique en demande un.
CHECKS: dict[EventType, DeterministicCheck] = {
    EventType.SPREAD_ABNORMAL: DeterministicCheck.EVALUATE_SPREAD,
    EventType.SETUP_EXPIRED: DeterministicCheck.EXPIRE_SETUP,
    EventType.BROKER_DISCONNECTED: DeterministicCheck.RECONCILE_BROKER,
    EventType.TRADING_DAY_RESET: DeterministicCheck.REFRESH_RISK_STATE,
    EventType.US_BLACKOUT_STARTED: DeterministicCheck.ENFORCE_NEWS_BLACKOUT,
    EventType.MACRO_RELEASED: DeterministicCheck.OBSERVE_POST_NEWS,
    EventType.ENTRY_LOCK_REACHED: DeterministicCheck.ENFORCE_ENTRY_LOCK,
    EventType.MANDATORY_FLAT_DUE: DeterministicCheck.EXECUTE_MANDATORY_FLAT,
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
        # Le budget de risque de la journee ne se rouvre pas sur avis.
        EventType.TRADING_DAY_RESET,
        # Hard gates horaires : les trois refus qui priment sur un setup
        # parfait (sections 10.3, 12.13 et 12.14).
        EventType.US_BLACKOUT_STARTED,
        EventType.MACRO_RELEASED,
        EventType.ENTRY_LOCK_REACHED,
        EventType.MANDATORY_FLAT_DUE,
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
