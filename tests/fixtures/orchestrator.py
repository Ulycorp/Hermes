"""Fixtures partagees des tests d'orchestration (phases 7-8)."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from agents import AgentRunner
from apps.orchestrator import AnalysisCycle, DecisionPipeline, HermesDecisionMaker
from domain.enums import DecisionType, Direction
from domain.models import HermesDecision, InstrumentMetadata, Pair
from infrastructure.hermes import (
    HermesProfile,
    InMemoryDecisionRepository,
    InMemorySetupRepository,
    InMemoryWatchConditionRepository,
    ScriptedInvoker,
)
from tests.fixtures.execution import INSTRUMENT, NOW, PAIR, VERSIONS
from tests.fixtures.execution import Harness as ExecutionHarness

__all__ = [
    "INSTRUMENT",
    "NOW",
    "PAIR",
    "VERSIONS",
    "OrchestratorHarness",
    "fundamental_payload",
    "hermes_decision_payload",
    "portfolio_payload",
    "review_payload",
    "technical_payload",
]

AS_OF = datetime(2026, 8, 3, 8, 55, tzinfo=UTC)

PROFILE = HermesProfile(model="test-model", max_budget_usd=1.0)
PROFILES = {"defaults": PROFILE, "HERMES": PROFILE}


def make_decision(**overrides: object) -> HermesDecision:
    """Decision TRADE complete par defaut ; surcharge libre."""
    base: dict[str, object] = {
        "source": "hermes",
        "decision": DecisionType.TRADE,
        "pair": PAIR,
        "direction": Direction.LONG,
        "entry": "1.0820",
        "stop": "1.0770",
        "target": "1.0920",
        "quality_score": 95,
        "summary": "Setup pullback valide sur H4, confirmation H1 cloturee.",
        "strategy_versions": VERSIONS,
    }
    base.update(overrides)
    return HermesDecision.model_validate(base)


def fundamental_payload(**overrides: object) -> dict[str, Any]:
    base: dict[str, Any] = {
        "agent": "fundamental",
        "pair": "EUR_USD",
        "as_of": AS_OF.isoformat(),
        "summary": "Divergence monetaire favorable a l'euro.",
        "facts": [
            {
                "kind": "FACT",
                "text": "CPI core au-dessus du consensus (z=1.25)",
                "source": "macro-data.get_release",
            }
        ],
        "interpretations": [
            {"kind": "INFERENCE", "text": "La BCE restera restrictive plus longtemps."}
        ],
        "risks": ["CPI US dans 3 jours"],
        "confidence": 0.84,
        "recommendation": "Biais haussier EUR_USD, horizon tactique.",
        "sources": ["macro-data.get_release", "macro-data.get_rate_data"],
        "bias": "BULLISH",
        "score": 82,
        "drivers": ["divergence monetaire"],
        "invalidation_conditions": ["surprise dovish BCE"],
        "next_refresh_triggers": ["MACRO_RELEASE:US_CPI"],
    }
    base.update(overrides)
    return base


def technical_payload(*, verdict: str = "WAIT", **overrides: object) -> dict[str, Any]:
    base: dict[str, Any] = {
        "agent": "technical",
        "pair": "EUR_USD",
        "as_of": AS_OF.isoformat(),
        "summary": "Structure haussiere H4, confirmation H1 en attente.",
        "facts": [
            {
                "kind": "FACT",
                "text": "Dow H4 BULLISH, derniere sequence HH-HL",
                "source": "technical-analysis.get_dow_structure",
            }
        ],
        "interpretations": [],
        "risks": [],
        "confidence": 0.7,
        "recommendation": "Attendre la cloture de la bougie de confirmation H1.",
        "sources": ["technical-analysis.get_technical_snapshot"],
        "verdict": verdict,
        "direction": "LONG",
        "gates_checked": {f"TECH-{n:03d}": True for n in range(31, 42)},
    }
    if verdict == "TRADE_CANDIDATE":
        base.update(
            {
                "entry": "1.0820",
                "stop": "1.0770",
                "target": "1.0920",
                "rr": "2.0",
                "score": 88,
                "summary": "Confirmation H1 cloturee sur support H4.",
                "recommendation": "Candidat long valide, R/R 2.0.",
            }
        )
    base.update(overrides)
    return base


def portfolio_payload(**overrides: object) -> dict[str, Any]:
    base: dict[str, Any] = {
        "agent": "portfolio",
        "pair": "EUR_USD",
        "as_of": AS_OF.isoformat(),
        "summary": "Aucune position ouverte, exposition nulle.",
        "facts": [
            {
                "kind": "FACT",
                "text": "0 position ouverte",
                "source": "portfolio.get_positions",
            }
        ],
        "interpretations": [],
        "risks": [],
        "confidence": 0.95,
        "recommendation": "Aucune contrainte de portefeuille.",
        "sources": ["portfolio.get_portfolio_snapshot"],
        "open_positions": 0,
        "currency_exposure": {},
    }
    base.update(overrides)
    return base


def review_payload(**overrides: object) -> dict[str, Any]:
    base: dict[str, Any] = {
        "agent": "review",
        "pair": "EUR_USD",
        "as_of": AS_OF.isoformat(),
        "summary": "Aucune objection bloquante.",
        "facts": [],
        "interpretations": [],
        "risks": [],
        "confidence": 0.8,
        "recommendation": "Aucune objection bloquante ; CPI US a surveiller.",
        "sources": ["technical-analysis.evaluate_setup_metrics"],
        "findings": [
            {
                "severity": "INFO",
                "topic": "event-risk",
                "detail": "CPI US dans 3 jours, hors de l'horizon du trade.",
            }
        ],
    }
    base.update(overrides)
    return base


def hermes_decision_payload(*, decision: str, **overrides: object) -> dict[str, Any]:
    base: dict[str, Any] = {
        "source": "hermes",
        "decision": decision,
        "pair": "EUR_USD",
        "strategy_versions": {"fundamental": "1.0.0", "technical": "1.0.0", "risk": "1.0.0"},
        "summary": f"Decision {decision}.",
    }
    if decision == "TRADE":
        base.update(
            {
                "direction": "LONG",
                "entry": "1.0820",
                "stop": "1.0770",
                "target": "1.0920",
                "quality_score": 95,
            }
        )
    if decision == "WAIT":
        base.update(
            {
                "watch_conditions": [
                    {"type": "CANDLE_CLOSE", "pair": "EUR_USD", "condition_payload": {"tf": "H1"}}
                ]
            }
        )
    base.update(overrides)
    return base


class OrchestratorHarness:
    """Pipeline + cycle complets sur dependances en memoire."""

    def __init__(self) -> None:
        self.execution = ExecutionHarness()
        self.decisions = InMemoryDecisionRepository()
        self.watches = InMemoryWatchConditionRepository()
        self.setups = InMemorySetupRepository()
        self.pipeline = DecisionPipeline(
            self.decisions,
            self.watches,
            self.setups,
            self.execution.risk,
            self.execution.gateway,
            instruments={str(PAIR): INSTRUMENT},
        )
        self.invoker = ScriptedInvoker()
        self.runner = AgentRunner(self.invoker, profiles=PROFILES)
        self.hermes = HermesDecisionMaker(
            self.invoker,
            profile=PROFILE,
            soul="SOUL de test",
            mcp_config_path=None,
        )
        self.cycle = AnalysisCycle(self.runner, self.hermes, self.pipeline)

    def enqueue_analysts(self, *, technical_verdict: str = "WAIT") -> None:
        self.invoker.enqueue_payload("FUNDAMENTAL_AGENT", fundamental_payload())
        self.invoker.enqueue_payload(
            "TECHNICAL_AGENT", technical_payload(verdict=technical_verdict)
        )
        self.invoker.enqueue_payload("PORTFOLIO_AGENT", portfolio_payload())


def make_instrument(pair: str) -> InstrumentMetadata:
    return INSTRUMENT.model_copy(update={"pair": Pair(pair)})


def unique_decision(**overrides: object) -> HermesDecision:
    return make_decision(id=uuid4(), **overrides)
