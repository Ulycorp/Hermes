"""Moteur post-news : ce qui se passe apres la publication (plan etape 10).

    « Hermes ne trade jamais le spike. »

Le silence qui precede la publication appartient au calendrier
(`engines/calendar/blackouts.py`) ; ce moteur prend la suite :

    T+0  -> observation, aucune conclusion
    T+15 -> lecture de la reaction (devise + taux 2 ans)
    T+45 -> mise a jour du driver et du plan
    puis -> entree uniquement sur pullback/retest technique

Entierement deterministe : aucun LLM, aucune horloge murale, aucun I/O. Le
droit d'executer n'existe que dans l'etat `READY`, et `READY` ne s'atteint
qu'au bout du chemin complet.
"""

from engines.postnews.config import DEFAULT_POSTNEWS_CONFIG, PostNewsEngineConfig
from engines.postnews.fomc import (
    FOMC_CURRENCY,
    FOMC_DECISION,
    FOMC_PRESS_CONFERENCE,
    FOMC_REANALYSIS,
    FOMC_USD_ENTRY_LOCK,
    FomcMilestone,
    fomc_affected_pairs,
    fomc_entry_allowed,
    fomc_execution_deferred,
    fomc_milestones,
    fomc_usd_entry_lock_at,
)
from engines.postnews.levels import compute_post_news_levels, is_retest_reached
from engines.postnews.reaction import (
    ENGINE_SOURCE,
    is_significant_reaction,
    measure_reaction,
    observation_window,
    post_event_candles,
    reference_atr,
    timeframe_of,
)
from engines.postnews.state_machine import (
    advance,
    can_advance,
    can_execute,
    expire_if_due,
    start_plan,
)
from engines.postnews.versions import (
    ALGORITHM_VERSIONS,
    POSTNEWS_ENGINE_VERSION,
    algorithm_version,
)

__all__ = [
    "ALGORITHM_VERSIONS",
    "DEFAULT_POSTNEWS_CONFIG",
    "ENGINE_SOURCE",
    "FOMC_CURRENCY",
    "FOMC_DECISION",
    "FOMC_PRESS_CONFERENCE",
    "FOMC_REANALYSIS",
    "FOMC_USD_ENTRY_LOCK",
    "POSTNEWS_ENGINE_VERSION",
    "FomcMilestone",
    "PostNewsEngineConfig",
    "advance",
    "algorithm_version",
    "can_advance",
    "can_execute",
    "compute_post_news_levels",
    "expire_if_due",
    "fomc_affected_pairs",
    "fomc_entry_allowed",
    "fomc_execution_deferred",
    "fomc_milestones",
    "fomc_usd_entry_lock_at",
    "is_retest_reached",
    "is_significant_reaction",
    "measure_reaction",
    "observation_window",
    "post_event_candles",
    "reference_atr",
    "start_plan",
    "timeframe_of",
]
