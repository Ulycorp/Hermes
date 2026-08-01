"""Les agents analystes (MASTER section 43, PLAN section 81).

    « Ne pas commencer par 20 agents. »

Quatre agents de decision (phase 8) plus le Post-Trade Agent (phase 11), qui
n'avait aucun declencheur avant l'analyse post-cloture. Les sous-agents
(MASTER sections 5-6) sont listes en `planned_subagents` — documentaires tant
que la mesure de cout/valeur n'existe pas (PLAN section 87 : mesurer, puis
elaguer).
"""

from typing import Final

from agents.spec import AgentSpec
from domain.models.analysis import (
    FundamentalAnalysis,
    PortfolioAssessment,
    PostTradeAnalysis,
    ReviewReport,
    TechnicalAnalysis,
)
from mcp.common import Role

FUNDAMENTAL: Final = AgentSpec(
    name="fundamental",
    role=Role.FUNDAMENTAL_AGENT,
    description="Applique la strategie fondamentale (relative macro event-driven).",
    prompt_path="agents/fundamental/PROMPT.md",
    output_model=FundamentalAnalysis,
    timeout_seconds=180.0,
    max_budget_usd=1.0,
    planned_subagents=(
        "CentralBankAnalyst",
        "RatesAnalyst",
        "InflationAnalyst",
        "EmploymentAnalyst",
        "GrowthAnalyst",
        "HousingAnalyst",
        "MacroDataAnalyst",
        "RiskSentimentAnalyst",
        "NewsEventAnalyst",
        "CurrencyRelativeStrengthAnalyst",
    ),
)

TECHNICAL: Final = AgentSpec(
    name="technical",
    role=Role.TECHNICAL_AGENT,
    description="Applique la strategie technique sur les resultats calcules des moteurs.",
    prompt_path="agents/technical/PROMPT.md",
    output_model=TechnicalAnalysis,
    timeout_seconds=180.0,
    max_budget_usd=1.0,
    planned_subagents=(
        "MarketStructureAnalyst",
        "ZoneAnalyst",
        "TrendAnalyst",
        "VolatilityAnalyst",
        "MomentumAnalyst",
        "SetupAnalyst",
        "ExecutionAnalyst",
    ),
)

PORTFOLIO: Final = AgentSpec(
    name="portfolio",
    role=Role.PORTFOLIO_AGENT,
    description="Vue portefeuille : positions, exposition, correlations, concentration.",
    prompt_path="agents/portfolio/PROMPT.md",
    output_model=PortfolioAssessment,
    timeout_seconds=120.0,
    max_budget_usd=0.5,
)

REVIEW: Final = AgentSpec(
    name="review",
    role=Role.REVIEW_AGENT,
    description="Contradicteur : cherche les raisons de ne pas trader, sans en inventer.",
    prompt_path="agents/review/PROMPT.md",
    output_model=ReviewReport,
    timeout_seconds=120.0,
    max_budget_usd=0.5,
)

POST_TRADE: Final = AgentSpec(
    name="post_trade",
    role=Role.POST_TRADE_AGENT,
    description="Juge le processus d'un trade clos, jamais son seul resultat.",
    prompt_path="agents/post_trade/PROMPT.md",
    output_model=PostTradeAnalysis,
    timeout_seconds=180.0,
    max_budget_usd=0.5,
)

#: Les agents actifs, par nom.
AGENTS: Final[dict[str, AgentSpec]] = {
    spec.name: spec for spec in (FUNDAMENTAL, TECHNICAL, PORTFOLIO, REVIEW, POST_TRADE)
}


def agent(name: str) -> AgentSpec:
    """Agent par nom ; KeyError si inconnu (une faute de frappe doit casser)."""
    return AGENTS[name]


__all__ = [
    "AGENTS",
    "FUNDAMENTAL",
    "PORTFOLIO",
    "POST_TRADE",
    "REVIEW",
    "TECHNICAL",
    "agent",
]
