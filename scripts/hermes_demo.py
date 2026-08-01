"""Demonstration du critere de sortie des phases 7-8 (MASTER sections 42-43).

    « Hermes est le seul composant produisant la decision metier finale. »
    « Chaque rapport arrive a Hermes et aucune delegation ne possede de
      capacite d'execution. »

Rejoue le scenario du PLAN section 80 avec un invocateur scripte (aucun LLM,
aucun cout) — toute la mecanique deterministe est reelle : runner d'agents,
cycle, pipeline, Risk Engine, Gateway, MockBroker.

    Acte 1 : fondamental bullish + technique WAIT
             -> Hermes WAIT -> WatchCondition creee
    Acte 2 : PRICE_ZONE_ENTERED, confirmation cloturee
             -> Hermes TRADE -> revue -> Risk approuve -> MockBroker rempli

Puis verifie deux garde-fous : un agent en echec interdit le TRADE
(ANALYSIS_INCOMPLETE), et une sortie d'Hermes hors schema ne produit aucune
decision.

Usage :
    python scripts/hermes_demo.py
"""

# Les assertions de ce script sont des verifications de scenario, comme
# dans les autres demos ; S101 ne s'applique pas a un outil de dev.
# ruff: noqa: S101
import asyncio
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.fixtures.execution import NOW, PAIR
from tests.fixtures.orchestrator import (
    OrchestratorHarness,
    hermes_decision_payload,
    review_payload,
)


async def scenario_plan_80() -> str:
    harness = OrchestratorHarness()

    harness.enqueue_analysts(technical_verdict="WAIT")
    harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="WAIT"))
    first = await harness.cycle.run(PAIR, trigger="DAILY_CYCLE", now=NOW)
    watches = await harness.watches.list_active(pair=PAIR)
    assert first.pipeline is not None

    harness.enqueue_analysts(technical_verdict="TRADE_CANDIDATE")
    harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="TRADE"))
    harness.invoker.enqueue_payload("REVIEW_AGENT", review_payload())
    harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="TRADE"))
    second = await harness.cycle.run(PAIR, trigger="PRICE_ZONE_ENTERED", now=NOW)
    assert second.pipeline is not None
    assert second.pipeline.execution is not None
    assert second.pipeline.execution.order is not None

    return (
        f"acte1 {first.pipeline.outcome.value} ({len(watches)} watch), "
        f"acte2 {second.pipeline.outcome.value} "
        f"(revue={'oui' if second.review_ran else 'non'}, "
        f"ordre {second.pipeline.execution.order.status.value})"
    )


async def incomplete_analysis_blocks_trade() -> str:
    harness = OrchestratorHarness()
    harness.invoker.enqueue_failure("FUNDAMENTAL_AGENT", "TIMEOUT")
    harness.enqueue_analysts(technical_verdict="TRADE_CANDIDATE")
    harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="TRADE"))
    harness.invoker.enqueue_payload("REVIEW_AGENT", review_payload())
    harness.invoker.enqueue_payload("HERMES", hermes_decision_payload(decision="TRADE"))

    report = await harness.cycle.run(PAIR, trigger="PRICE_ZONE_ENTERED", now=NOW)
    assert report.pipeline is not None
    return (
        f"{report.pipeline.outcome.value} ({report.pipeline.detail}), "
        f"{len(harness.execution.repository)} ordre(s)"
    )


async def off_schema_decision_is_never_interpreted() -> str:
    harness = OrchestratorHarness()
    harness.enqueue_analysts()
    harness.invoker.enqueue_payload("HERMES", {"decision": "ACHETE_TOUT"})

    report = await harness.cycle.run(PAIR, trigger="DAILY_CYCLE", now=NOW)
    return f"echec {report.hermes_failure}, {len(harness.decisions)} decision(s) persistee(s)"


async def scenario(title: str, expected: str, run: Callable[[], Awaitable[str]]) -> bool:
    outcome = await run()
    ok = outcome == expected
    print(f"[{'OK ' if ok else 'ECHEC'}] {title}")
    print(f"        attendu : {expected}")
    print(f"        obtenu  : {outcome}")
    return ok


async def main() -> int:
    results = [
        await scenario(
            "PLAN §80 - WAIT + watch, puis reveil, revue et execution",
            "acte1 WATCHING (1 watch), acte2 EXECUTED (revue=oui, ordre FILLED)",
            scenario_plan_80,
        ),
        await scenario(
            "PLAN §151 - agent en echec : TRADE refuse par le pipeline",
            "REFUSED (ANALYSIS_INCOMPLETE), 0 ordre(s)",
            incomplete_analysis_blocks_trade,
        ),
        await scenario(
            "PLAN §78 - sortie hors schema : aucune decision, rien n'est devine",
            "echec SCHEMA_MISMATCH, 0 decision(s) persistee(s)",
            off_schema_decision_is_never_interpreted,
        ),
    ]
    print()
    if all(results):
        print("Hermes est le seul composant produisant la decision metier finale.")
        return 0
    print("ECHEC : au moins un garde-fou ne fonctionne pas.")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
