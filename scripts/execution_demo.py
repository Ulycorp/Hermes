"""Demonstration du critere de sortie de la phase 5 (MASTER section 40).

    « Trade demo de bout en bout uniquement apres validation Risk Engine. »

Rejoue la chaine complete, sans base de donnees :

    proposition -> Risk Engine (APPROVED + jeton signe)
                -> Execution Gateway (verification du jeton)
                -> MockBroker (fill)
                -> mouvement de prix -> TP atteint
                -> cloture enregistree -> LOCKED_WIN

Puis verifie les garde-fous : rejeu sans second ordre, jeton reutilise
refuse, execution sans jeton valide refusee, reconciliation d'un ecart.

Usage :
    python scripts/execution_demo.py
"""

import asyncio
import sys
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from pydantic import SecretStr

from domain.enums import Direction, OrderSide
from domain.models import (
    BrokerPosition,
    ExecutionRequest,
    InstrumentMetadata,
    Money,
    Pair,
    Price,
    RiskEvaluation,
    StrategyVersionSet,
    TradeProposal,
)
from engines.risk import RiskEngineConfig
from gateways.execution import ExecutionGateway, ReconciliationService
from infrastructure.broker import MockBroker, MockBrokerConfig
from infrastructure.config import Settings
from infrastructure.execution import InMemoryExecutionRepository
from infrastructure.risk import (
    InMemoryRiskEvaluationRepository,
    InMemoryRiskStateRepository,
    RiskService,
)

D = Decimal
NOW = datetime(2026, 8, 3, 9, 0, tzinfo=UTC)
PAIR = Pair("EUR_USD")
VERSIONS = StrategyVersionSet(fundamental="1.0.0", technical="1.0.0", risk="1.0.0")
INSTRUMENT = InstrumentMetadata(
    pair=PAIR,
    pip_size=D("0.0001"),
    quote_to_account_rate=D(1),
    account_currency="EUR",
)
SIGNING_KEY = SecretStr("cle-de-demonstration-uniquement")


def settings() -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        trading_mode="DEMO_AUTONOMOUS",
        execution_signing_key=SIGNING_KEY,
        database_url="postgresql+asyncpg://demo:demo@localhost:5432/demo",
    )


def proposal() -> TradeProposal:
    return TradeProposal(
        decision_id=uuid4(),
        pair=PAIR,
        direction=Direction.LONG,
        entry=Price(D("1.0820")),
        stop=Price(D("1.0770")),
        target=Price(D("1.0920")),
        quality_score=95,
        strategy_versions=VERSIONS,
    )


def build() -> tuple[
    MockBroker, RiskService, InMemoryExecutionRepository, ExecutionGateway, ReconciliationService
]:
    config = settings()
    broker = MockBroker(
        balance=Money.of(D(100000), "EUR"),
        config=MockBrokerConfig(slippage=D("0.0001")),
    )
    broker.set_price(PAIR, D("1.0820"))
    risk = RiskService(
        InMemoryRiskStateRepository(),
        InMemoryRiskEvaluationRepository(),
        config=RiskEngineConfig(),
        reference_equity=Money.of(D(100000), "EUR"),
        signing_key=SIGNING_KEY,
    )
    repository = InMemoryExecutionRepository()
    gateway = ExecutionGateway(repository, broker, risk, settings=config)
    reconciliation = ReconciliationService(repository, broker, risk)
    return broker, risk, repository, gateway, reconciliation


def request_for(evaluation: RiskEvaluation, *, quantity: Decimal | None = None) -> ExecutionRequest:
    approval = evaluation.approval
    assert approval is not None  # noqa: S101 - garanti par l'appelant
    return ExecutionRequest(
        decision_id=approval.decision_id,
        approval=approval,
        pair=approval.pair,
        side=OrderSide.BUY,
        quantity=quantity if quantity is not None else approval.max_quantity,
        requested_price=Price(D("1.0820")),
        stop=approval.stop,
        target=approval.target,
    )


async def end_to_end() -> str:
    broker, risk, _repo, gateway, _rec = build()
    evaluation = await risk.evaluate(proposal(), instrument=INSTRUMENT, now=NOW)
    if not evaluation.approved or evaluation.approval is None:
        return f"refus inattendu du Risk Engine : {evaluation.reason}"

    result = await gateway.execute(request_for(evaluation), now=NOW)
    if not result.accepted:
        return f"execution refusee : {result.reason}"

    # Le prix atteint le take-profit : le broker ferme la position.
    closed = broker.advance_price(PAIR, D("1.0920"))
    if not closed or closed[0].close_reason is None:
        return "aucune cloture declenchee par le mouvement de prix"
    await gateway.record_broker_closure(
        closed[0].broker_position_id,
        closed[0].realized_pnl,
        now=NOW + timedelta(hours=2),
    )
    state = await risk.current_state(now=NOW + timedelta(hours=2))
    return f"{result.reason}, cloture {closed[0].close_reason.value}, {state.lock_state.value}"


async def replay_is_idempotent() -> str:
    _broker, risk, repository, gateway, _rec = build()
    evaluation = await risk.evaluate(proposal(), instrument=INSTRUMENT, now=NOW)
    request = request_for(evaluation)

    first = await gateway.execute(request, now=NOW)
    second = await gateway.execute(request, now=NOW)
    return (
        f"1er {first.outcome.value}, 2e {second.outcome.value}, {len(repository)} ordre(s) en base"
    )


async def approval_is_single_use() -> str:
    _broker, risk, _repo, gateway, _rec = build()
    evaluation = await risk.evaluate(proposal(), instrument=INSTRUMENT, now=NOW)

    await gateway.execute(request_for(evaluation), now=NOW)
    # Nouvelle requete, meme jeton : doit etre refusee.
    reused = await gateway.execute(request_for(evaluation), now=NOW)
    return f"reutilisation {reused.reason}"


async def forged_token_is_refused() -> str:
    _broker, risk, _repo, gateway, _rec = build()
    evaluation = await risk.evaluate(proposal(), instrument=INSTRUMENT, now=NOW)
    approval = evaluation.approval
    if approval is None:
        return "aucun jeton emis"
    # Hermes tente de doubler la taille autorisee sans re-signer.
    forged = approval.model_copy(update={"max_quantity": approval.max_quantity * 10})
    request = request_for(evaluation).model_copy(
        update={"approval": forged, "quantity": forged.max_quantity}
    )

    result = await gateway.execute(request, now=NOW)
    return f"jeton falsifie {result.reason}"


async def reconciliation_detects_drift() -> str:
    broker, risk, _repo, gateway, reconciliation = build()
    evaluation = await risk.evaluate(proposal(), instrument=INSTRUMENT, now=NOW)
    await gateway.execute(request_for(evaluation), now=NOW)

    # Une position apparait chez le broker sans que le systeme la connaisse.
    broker.inject_position(
        BrokerPosition(
            broker_position_id="pos-fantome",
            pair=PAIR,
            direction=Direction.LONG,
            quantity=D(50000),
            entry_price=Price(D("1.0800")),
            opened_at=NOW,
        )
    )
    report = await reconciliation.reconcile(now=NOW)
    state = await risk.current_state(now=NOW)
    kinds = ", ".join(d.kind.value for d in report.discrepancies)
    return f"{kinds}, {state.lock_state.value}"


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
            "MASTER §40 - trade demo de bout en bout apres validation Risk",
            "ORDER_FILLED, cloture TARGET_HIT, LOCKED_WIN",
            end_to_end,
        ),
        await scenario(
            "PLAN §64 - rejeu de la meme requete : aucun second ordre",
            "1er EXECUTED, 2e DUPLICATE, 1 ordre(s) en base",
            replay_is_idempotent,
        ),
        await scenario(
            "MASTER §9 - un jeton ne finance qu'un seul ordre",
            "reutilisation APPROVAL_ALREADY_USED",
            approval_is_single_use,
        ),
        await scenario(
            "MASTER §9 - jeton modifie apres emission",
            "jeton falsifie APPROVAL_SIGNATURE_INVALID",
            forged_token_is_refused,
        ),
        await scenario(
            "PLAN §65 - position broker inconnue -> kill switch",
            "MISSING_LOCAL, KILL_SWITCH",
            reconciliation_detects_drift,
        ),
    ]
    print()
    if all(results):
        print("La chaine Hermes -> Risk -> Gateway -> Broker respecte ses garde-fous.")
        return 0
    print("ECHEC : au moins un garde-fou ne fonctionne pas.")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
