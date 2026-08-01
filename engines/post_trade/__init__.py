"""Post-Trade Engine : reconstruction deterministe et rendu (PLAN sections 99-104).

Comme les autres moteurs : aucun LLM, aucune horloge murale. Le jugement de
processus appartient au Post-Trade Agent, qui recoit ce que ce moteur a
calcule (PLAN section 102).

L'enrichissement day trading y ajoute le journal des refus (plan §16.2) et la
revue de plan quotidienne (§16.3) : le soir, la question n'est pas seulement
« ce trade etait-il bon ? » mais « le plan du matin etait-il bon ? ».
"""

from engines.post_trade.no_trade import (
    NoTradeCount,
    NoTradeJournal,
    aggregate_no_trade,
    describe_refusals,
)
from engines.post_trade.plan_review import PlanObservation, build_plan_review
from engines.post_trade.reconstruction import (
    build_price_path,
    build_timeline,
    classify_outcome,
)
from engines.post_trade.report import render_markdown
from engines.post_trade.versions import POST_TRADE_ENGINE_VERSION

__all__ = [
    "POST_TRADE_ENGINE_VERSION",
    "NoTradeCount",
    "NoTradeJournal",
    "PlanObservation",
    "aggregate_no_trade",
    "build_plan_review",
    "build_price_path",
    "build_timeline",
    "classify_outcome",
    "describe_refusals",
    "render_markdown",
]
