"""Agents analystes (MASTER section 4, PLAN sections 81-87).

Tous sont des analystes : ils collectent, calculent, critiquent et
recommandent. Aucun ne decide, aucun n'execute — leurs rapports reviennent a
Hermes (invariant 1), et leurs roles ne voient aucun outil d'ecriture
(phase 6).
"""

from agents.catalogue import (
    AGENTS,
    FUNDAMENTAL,
    PORTFOLIO,
    POST_TRADE,
    REVIEW,
    TECHNICAL,
    agent,
)
from agents.runner import AgentRunner
from agents.spec import AgentSpec, servers_for

__all__ = [
    "AGENTS",
    "FUNDAMENTAL",
    "PORTFOLIO",
    "POST_TRADE",
    "REVIEW",
    "TECHNICAL",
    "AgentRunner",
    "AgentSpec",
    "agent",
    "servers_for",
]
