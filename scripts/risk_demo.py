"""Demonstration du Risk Engine : les journees types de sheet.md §41-46.

Rejoue, sans base de donnees, les exemples chiffres du document de money
management et verifie que le moteur reproduit chaque conclusion :

    §41 journee parfaite    : 1 % gagnant -> LOCKED_WIN
    §42 deux pertes         : 1 % SL + 1 % SL -> LOCKED_TWO_LOSSES
    §43 deux trades prudents: 0,5 + 0,75 SL -> plus aucun trade
    §45 positions heritees  : 2 ouvertes -> une seule nouvelle possible
    §46 budget insuffisant  : 1 % + 0,75 % reserves -> reste 0,25 % -> refus

Usage :
    python scripts/risk_demo.py
"""

import asyncio
import sys
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from domain.enums import Direction
from domain.models import (
    InstrumentMetadata,
    Money,
    Pair,
    Price,
    StrategyVersionSet,
    TradeProposal,
)
from engines.risk import RiskEngineConfig
from infrastructure.risk import (
    InMemoryRiskEvaluationRepository,
    InMemoryRiskStateRepository,
    RiskService,
)

D = Decimal
NOW = datetime(2026, 8, 3, 9, 0, tzinfo=UTC)  # un lundi, apres le reset 00:00
VERSIONS = StrategyVersionSet(fundamental="1.0.0", technical="1.0.0", risk="1.0.0")
INSTRUMENT = InstrumentMetadata(
    pair=Pair("EUR_USD"),
    pip_size=D("0.0001"),
    quote_to_account_rate=D(1),
    account_currency="EUR",
)


def proposal(quality: int, *, rr_target: str = "1.0920") -> TradeProposal:
    return TradeProposal(
        pair=Pair("EUR_USD"),
        direction=Direction.LONG,
        entry=Price(D("1.0820")),
        stop=Price(D("1.0770")),
        target=Price(D(rr_target)),
        quality_score=quality,
        strategy_versions=VERSIONS,
    )


def service() -> RiskService:
    return RiskService(
        InMemoryRiskStateRepository(),
        InMemoryRiskEvaluationRepository(),
        config=RiskEngineConfig(),
        reference_equity=Money.of(D(100000), "EUR"),
    )


async def scenario(title: str, expected: str, run: Callable[[], Awaitable[str]]) -> bool:
    outcome = await run()
    ok = outcome == expected
    status = "OK " if ok else "ECHEC"
    print(f"[{status}] {title}\n        attendu : {expected}\n        obtenu  : {outcome}")
    return ok


async def perfect_day() -> str:
    svc = service()
    evaluation = await svc.evaluate(proposal(95), instrument=INSTRUMENT, now=NOW)
    await svc.order_placed(order_id="t1", risk_pct=evaluation.risk_pct or D(1), now=NOW)
    await svc.order_filled(order_id="t1", now=NOW)
    state = await svc.position_closed(
        position_id="t1", realized_pnl=Money.of(D(2000), "EUR"), now=NOW + timedelta(hours=2)
    )
    second = await svc.evaluate(proposal(95), instrument=INSTRUMENT, now=NOW + timedelta(hours=3))
    return f"{state.lock_state.value}, second trade {second.reason}"


async def two_losses() -> str:
    svc = service()
    for index in range(2):
        at = NOW + timedelta(hours=index)
        evaluation = await svc.evaluate(proposal(95), instrument=INSTRUMENT, now=at)
        order = f"t{index}"
        await svc.order_placed(order_id=order, risk_pct=evaluation.risk_pct or D(1), now=at)
        await svc.order_filled(order_id=order, now=at)
        state = await svc.position_closed(
            position_id=order,
            realized_pnl=Money.of(D(-1000), "EUR"),
            now=at + timedelta(minutes=30),
        )
    third = await svc.evaluate(proposal(95), instrument=INSTRUMENT, now=NOW + timedelta(hours=4))
    return f"{state.lock_state.value}, troisieme trade {third.reason}"


async def two_prudent_trades() -> str:
    svc = service()
    for index, pct in enumerate((D("0.5"), D("0.75"))):
        at = NOW + timedelta(hours=index)
        await svc.order_placed(order_id=f"t{index}", risk_pct=pct, now=at)
        await svc.order_filled(order_id=f"t{index}", now=at)
        await svc.position_closed(
            position_id=f"t{index}",
            realized_pnl=Money.of(-D(100000) * pct / 100, "EUR"),
            now=at + timedelta(minutes=30),
        )
    third = await svc.evaluate(proposal(95), instrument=INSTRUMENT, now=NOW + timedelta(hours=4))
    return f"troisieme trade {third.reason}"


async def inherited_positions() -> str:
    svc = service()
    yesterday = NOW - timedelta(days=1)
    for order in ("a", "b"):
        await svc.order_placed(order_id=order, risk_pct=D("1.0"), now=yesterday)
        await svc.order_filled(order_id=order, now=yesterday)
    first = await svc.evaluate(proposal(95), instrument=INSTRUMENT, now=NOW)
    await svc.order_placed(order_id="c", risk_pct=first.risk_pct or D(1), now=NOW)
    await svc.order_filled(order_id="c", now=NOW)
    second = await svc.evaluate(proposal(95), instrument=INSTRUMENT, now=NOW + timedelta(hours=1))
    return f"premier {first.reason}, second {second.reason}"


async def insufficient_budget() -> str:
    """Perte superieure au risque theorique (gap/slippage, sheet §31).

    Un trade a 1 % clôture a -1,6 % : il reste un slot de trade (1/2) mais le
    budget restant tombe a 0,4 % < 0,5 % -> verrou budget (sheet §21, §46).
    """
    svc = service()
    await svc.order_placed(order_id="a", risk_pct=D("1.0"), now=NOW)
    await svc.order_filled(order_id="a", now=NOW)
    await svc.position_closed(
        position_id="a",
        realized_pnl=Money.of(D(-1600), "EUR"),
        now=NOW + timedelta(minutes=30),
    )
    second = await svc.evaluate(proposal(95), instrument=INSTRUMENT, now=NOW + timedelta(hours=1))
    return f"second trade {second.reason}"


async def main() -> int:
    results = [
        await scenario(
            "sheet §41 - journee parfaite (1 % gagnant)",
            "LOCKED_WIN, second trade DAILY_LOCKED_WIN",
            perfect_day,
        ),
        await scenario(
            "sheet §42 - deux pertes (1 % + 1 %)",
            "LOCKED_TWO_LOSSES, troisieme trade DAILY_LOCKED_TWO_LOSSES",
            two_losses,
        ),
        await scenario(
            "sheet §43 - deux trades prudents (0,5 + 0,75 en perte)",
            "troisieme trade DAILY_LOCKED_TWO_LOSSES",
            two_prudent_trades,
        ),
        await scenario(
            "sheet §45 - deux positions heritees de la veille",
            "premier APPROVED_WITHIN_LIMITS, second MAX_OPEN_POSITIONS_REACHED",
            inherited_positions,
        ),
        await scenario(
            "sheet §21/§31 - budget epuise par un slippage au-dela du stop",
            "second trade DAILY_RISK_BUDGET_EXHAUSTED",
            insufficient_budget,
        ),
    ]
    print()
    if all(results):
        print("Le moteur reproduit les cinq journees types du document de risk.")
        return 0
    print("ECHEC : au moins un scenario ne correspond pas au document.")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
