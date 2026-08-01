"""Post-Trade Engine : reconstruction deterministe et rendu (PLAN sections 99-104).

Comme les autres moteurs : aucun LLM, aucune horloge murale. Le jugement de
processus appartient au Post-Trade Agent, qui recoit ce que ce moteur a
calcule (PLAN section 102).
"""

from engines.post_trade.reconstruction import (
    build_price_path,
    build_timeline,
    classify_outcome,
)
from engines.post_trade.report import render_markdown
from engines.post_trade.versions import POST_TRADE_ENGINE_VERSION

__all__ = [
    "POST_TRADE_ENGINE_VERSION",
    "build_price_path",
    "build_timeline",
    "classify_outcome",
    "render_markdown",
]
