"""Demonstration du critere de sortie de la phase 6 (MASTER section 41).

    « Chaque role ne voit que les outils necessaires. »
    « Le Broker MCP write doit etre inaccessible aux analystes. »

Le script assemble les sept serveurs sur des dependances en memoire, affiche
la matrice de permissions, puis rejoue les trois tests explicites du
PLAN section 74 :

    Technical Agent cannot place order
    Fundamental Agent cannot close position
    Hermes cannot call raw broker write

et deux garde-fous supplementaires : un outil sans source echoue bruyamment
plutot que d'inventer une donnee, et le jeton d'approbation ne sort jamais du
Risk MCP.

Usage :
    python scripts/mcp_demo.py
"""

import asyncio
import sys
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from pydantic import SecretStr

from domain.enums import Direction, Timeframe
from domain.models import (
    InstrumentMetadata,
    Money,
    Pair,
    Price,
    StrategyVersionSet,
    TradeProposal,
)
from engines.risk import RiskEngineConfig
from infrastructure.broker import MockBroker, MockBrokerConfig
from infrastructure.config import Settings
from infrastructure.execution import InMemoryExecutionRepository
from infrastructure.macro_data import NullMacroDataProvider
from infrastructure.market_data import InMemoryCandleRepository, MockMarketDataProvider
from infrastructure.risk import (
    InMemoryRiskEvaluationRepository,
    InMemoryRiskStateRepository,
    RiskService,
)
from mcp.broker import build_broker_read_server, build_broker_write_server
from mcp.catalogue import CATALOGUE, permission_matrix, write_tools
from mcp.common import MCPServer, Role, ToolError, tools_call
from mcp.macro_data import build_macro_data_server
from mcp.market_data import build_market_data_server
from mcp.portfolio import build_portfolio_server
from mcp.risk import build_risk_server
from mcp.technical_analysis import build_technical_analysis_server

D = Decimal
NOW = datetime(2026, 8, 3, 13, 0, tzinfo=UTC)
PAIR = Pair("EUR_USD")
INSTRUMENT = InstrumentMetadata(
    pair=PAIR,
    pip_size=D("0.0001"),
    quote_to_account_rate=D(1),
    account_currency="EUR",
)


async def build_servers() -> dict[str, MCPServer]:
    """Assemble les sept serveurs sur des dependances en memoire."""
    candles = InMemoryCandleRepository()
    provider = MockMarketDataProvider(seed=11)
    for timeframe in (Timeframe.W1, Timeframe.D1, Timeframe.H4, Timeframe.H1):
        await candles.insert_many(
            await provider.fetch_candles(
                PAIR,
                timeframe,
                start=datetime(2025, 1, 1, tzinfo=UTC),
                end=NOW,
            )
        )

    risk = RiskService(
        InMemoryRiskStateRepository(),
        InMemoryRiskEvaluationRepository(),
        config=RiskEngineConfig(),
        reference_equity=Money.of(D(100000), "EUR"),
        signing_key=SecretStr("cle-de-demonstration-uniquement"),
    )
    broker = MockBroker(
        balance=Money.of(D(100000), "EUR"), config=MockBrokerConfig(slippage=D("0.0001"))
    )
    settings = Settings(
        _env_file=None,
        environment="test",
        trading_mode="DEMO_AUTONOMOUS",
        database_url="postgresql+asyncpg://demo:demo@localhost:5432/demo",
    )

    return {
        "market-data": build_market_data_server(candles),
        "macro-data": build_macro_data_server(NullMacroDataProvider()),
        "technical-analysis": build_technical_analysis_server(candles),
        "portfolio": build_portfolio_server(
            InMemoryExecutionRepository(), risk, candles_port=candles
        ),
        "risk": build_risk_server(risk),
        "broker-read": build_broker_read_server(broker),
        "broker-write": build_broker_write_server(broker, settings=settings),
    }


def print_matrix() -> None:
    print("Matrice de permissions (MASTER section 41)")
    print("-" * 72)
    for role, tools in sorted(permission_matrix().items()):
        servers = sorted({name.split(".")[0] for name in tools})
        print(f"  {role:<20} {len(tools):>3} outils  {', '.join(servers) or '(aucun)'}")
    print()
    print(f"  Outils d'ecriture du systeme : {len(write_tools())}")
    for spec in write_tools():
        roles = ", ".join(sorted(role.value for role in spec.allowed_roles))
        print(f"    {spec.qualified_name:<32} -> {roles}")
    print()


async def technical_agent_cannot_place_order(servers: dict[str, MCPServer]) -> str:
    server = servers["broker-write"]
    visible = server.list_tools(Role.TECHNICAL_AGENT)
    result = await tools_call(
        server,
        "place_order",
        {
            "request": {
                "client_order_id": "hx-demo",
                "pair": "EUR_USD",
                "side": "BUY",
                "order_type": "MARKET",
                "quantity": "1000",
                "requested_price": "1.0820",
                "stop": "1.0770",
                "target": "1.0920",
            }
        },
        role=Role.TECHNICAL_AGENT,
    )
    return f"{result['structuredContent']['code']}, {len(visible)} outil(s) visible(s)"


async def fundamental_agent_cannot_close_position(servers: dict[str, MCPServer]) -> str:
    server = servers["broker-write"]
    visible = server.list_tools(Role.FUNDAMENTAL_AGENT)
    result = await tools_call(
        server, "close_position", {"broker_position_id": "pos-1"}, role=Role.FUNDAMENTAL_AGENT
    )
    return f"{result['structuredContent']['code']}, {len(visible)} outil(s) visible(s)"


async def hermes_cannot_call_broker_write(servers: dict[str, MCPServer]) -> str:
    server = servers["broker-write"]
    visible = server.list_tools(Role.HERMES)
    result = await tools_call(
        server, "cancel_order", {"broker_order_id": "ord-1"}, role=Role.HERMES
    )
    return f"{result['structuredContent']['code']}, {len(visible)} outil(s) visible(s)"


async def missing_source_fails_loudly(servers: dict[str, MCPServer]) -> str:
    macro = await tools_call(
        servers["macro-data"],
        "get_consensus",
        {"release_id": "US_CPI_CORE_MOM"},
        role=Role.FUNDAMENTAL_AGENT,
    )
    spread = await tools_call(
        servers["market-data"], "get_spread", {"pair": "EUR_USD"}, role=Role.HERMES
    )
    return (
        f"macro {macro['structuredContent']['code']}, spread {spread['structuredContent']['code']}"
    )


async def approval_token_never_leaves_risk(servers: dict[str, MCPServer]) -> str:
    proposal = TradeProposal(
        decision_id=uuid4(),
        pair=PAIR,
        direction=Direction.LONG,
        entry=Price(D("1.0820")),
        stop=Price(D("1.0770")),
        target=Price(D("1.0920")),
        quality_score=95,
        strategy_versions=StrategyVersionSet(fundamental="1.0.0", technical="1.0.0", risk="1.0.0"),
    )
    payload = {
        "proposal": proposal.model_dump(mode="json"),
        "instrument": INSTRUMENT.model_dump(mode="json"),
        "now": NOW.isoformat(),
    }
    result = await tools_call(servers["risk"], "evaluate_trade", payload, role=Role.HERMES)
    body = result["structuredContent"]
    approved = body["evaluation"]["approved"]
    issued = body["approval_issued"]
    leaked = body["evaluation"]["approval"] is not None
    return f"approuve={approved}, jeton emis={issued}, jeton rendu={leaked}"


async def technical_tools_answer(servers: dict[str, MCPServer]) -> str:
    server = servers["technical-analysis"]
    dow = await tools_call(
        server,
        "get_dow_structure",
        {"pair": "EUR_USD", "timeframe": "D1", "as_of": NOW.isoformat()},
        role=Role.TECHNICAL_AGENT,
    )
    zones = await tools_call(
        server, "get_zones", {"pair": "EUR_USD", "as_of": NOW.isoformat()}, role=Role.HERMES
    )
    regime = dow["structuredContent"]["dow"]["regime"]
    count = sum(len(view["zones"]) for view in zones["structuredContent"]["timeframes"].values())
    return f"regime {regime}, {count} zone(s)"


async def scenario(title: str, expected: str, run: Callable[[], Awaitable[str]]) -> bool:
    try:
        outcome = await run()
    except ToolError as error:  # pragma: no cover - un refus doit rester un resultat
        outcome = f"exception {error.code.value}"
    ok = outcome == expected
    print(f"[{'OK ' if ok else 'ECHEC'}] {title}")
    print(f"        attendu : {expected}")
    print(f"        obtenu  : {outcome}")
    return ok


async def main() -> int:
    print_matrix()
    servers = await build_servers()

    results = [
        await scenario(
            "PLAN §74 - Technical Agent cannot place order",
            "PERMISSION_DENIED, 0 outil(s) visible(s)",
            lambda: technical_agent_cannot_place_order(servers),
        ),
        await scenario(
            "PLAN §74 - Fundamental Agent cannot close position",
            "PERMISSION_DENIED, 0 outil(s) visible(s)",
            lambda: fundamental_agent_cannot_close_position(servers),
        ),
        await scenario(
            "PLAN §74 - Hermes cannot call raw broker write",
            "PERMISSION_DENIED, 0 outil(s) visible(s)",
            lambda: hermes_cannot_call_broker_write(servers),
        ),
        await scenario(
            "MASTER §8 - une source absente echoue, elle n'invente pas",
            "macro SOURCE_UNAVAILABLE, spread SOURCE_UNAVAILABLE",
            lambda: missing_source_fails_loudly(servers),
        ),
        await scenario(
            "MASTER §9 - le jeton d'approbation ne sort pas du Risk MCP",
            "approuve=True, jeton emis=True, jeton rendu=False",
            lambda: approval_token_never_leaves_risk(servers),
        ),
        await scenario(
            "MASTER §8.3 - les outils techniques repondent, de maniere deterministe",
            "regime RANGE, 21 zone(s)",
            lambda: technical_tools_answer(servers),
        ),
    ]

    print()
    print(f"Catalogue : {len(CATALOGUE)} outils sur {len({s.server for s in CATALOGUE})} serveurs.")
    if all(results):
        print("Chaque role ne voit que les outils necessaires.")
        return 0
    print("ECHEC : au moins une permission ne se comporte pas comme prevu.")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
