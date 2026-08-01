"""Harnais commun des tests MCP : les sept serveurs sur des dependances en memoire."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from pydantic import SecretStr

from domain.enums import Direction, PositionState, Timeframe, TradingMode
from domain.models import Candle, InstrumentMetadata, Money, Pair, Position, Price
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
from mcp.common import MCPServer
from mcp.macro_data import build_macro_data_server
from mcp.market_data import build_market_data_server
from mcp.portfolio import build_portfolio_server
from mcp.risk import build_risk_server
from mcp.technical_analysis import build_technical_analysis_server
from tests.fixtures.session_context import ConformingSessionSource

D = Decimal

NOW = datetime(2026, 8, 3, 13, 0, tzinfo=UTC)
HISTORY_START = datetime(2025, 6, 1, tzinfo=UTC)
PAIR = Pair("EUR_USD")
OTHER_PAIR = Pair("GBP_USD")
SIGNING_KEY = SecretStr("cle-de-test-mcp")

INSTRUMENT = InstrumentMetadata(
    pair=PAIR,
    pip_size=D("0.0001"),
    quote_to_account_rate=D(1),
    account_currency="EUR",
)


def make_settings(mode: TradingMode = TradingMode.DEMO_AUTONOMOUS) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        trading_mode=mode,
        database_url="postgresql+asyncpg://demo:demo@localhost:5432/demo",
    )


def make_position(
    *,
    pair: Pair = PAIR,
    direction: Direction = Direction.LONG,
    quantity: Decimal = D(100000),
    entry: str = "1.0800",
    closed: bool = False,
    realized: Decimal | None = None,
) -> Position:
    return Position(
        source="test",
        pair=pair,
        direction=direction,
        state=PositionState.CLOSED if closed else PositionState.OPEN,
        quantity=quantity,
        filled_entry=Price(D(entry)),
        stop=Price(D("1.0700")),
        target=Price(D("1.0950")),
        broker_position_id=f"pos-{pair}-{direction.value}",
        client_order_id=f"cli-{pair}-{direction.value}",
        opened_at=NOW,
        closed_at=NOW if closed else None,
        realized_pnl=Money(amount=realized, currency="EUR") if realized is not None else None,
    )


@dataclass
class Harness:
    """Sept serveurs partageant les memes dependances en memoire."""

    candles: InMemoryCandleRepository
    executions: InMemoryExecutionRepository
    risk: RiskService
    broker: MockBroker
    settings: Settings
    servers: dict[str, MCPServer]

    def server(self, name: str) -> MCPServer:
        return self.servers[name]


#: Series mock memoisees. Le provider est deterministe — (seed, paire,
#: timeframe, index) -> bougie — donc les regenerer a chaque test coute des
#: minutes de CI pour un resultat identique. Chaque harnais recoit malgre tout
#: son propre depot : aucun test ne partage d'etat mutable.
_SERIES_CACHE: dict[tuple[str, Timeframe], list[Candle]] = {}

_HARNESS_TIMEFRAMES = (Timeframe.W1, Timeframe.D1, Timeframe.H4, Timeframe.H1)


async def _series_for(pair: Pair, timeframe: Timeframe) -> list[Candle]:
    key = (str(pair), timeframe)
    if key not in _SERIES_CACHE:
        provider = MockMarketDataProvider(seed=11)
        _SERIES_CACHE[key] = await provider.fetch_candles(
            pair, timeframe, start=HISTORY_START, end=NOW
        )
    return _SERIES_CACHE[key]


async def build_harness(
    *,
    mode: TradingMode = TradingMode.DEMO_AUTONOMOUS,
    with_candles: bool = True,
    pairs: tuple[Pair, ...] = (PAIR, OTHER_PAIR),
    theme_taxonomy: dict[str, tuple[str, ...]] | None = None,
) -> Harness:
    candles = InMemoryCandleRepository()
    if with_candles:
        for pair in pairs:
            for timeframe in _HARNESS_TIMEFRAMES:
                await candles.insert_many(list(await _series_for(pair, timeframe)))

    executions = InMemoryExecutionRepository()
    risk = RiskService(
        InMemoryRiskStateRepository(),
        InMemoryRiskEvaluationRepository(),
        config=RiskEngineConfig(),
        reference_equity=Money.of(D(100000), "EUR"),
        signing_key=SIGNING_KEY,
        session_source=ConformingSessionSource(),
    )
    broker = MockBroker(
        balance=Money.of(D(100000), "EUR"), config=MockBrokerConfig(slippage=D("0.0001"))
    )
    broker.set_price(PAIR, D("1.0850"))
    settings = make_settings(mode)

    servers = {
        "market-data": build_market_data_server(candles),
        "macro-data": build_macro_data_server(NullMacroDataProvider()),
        "technical-analysis": build_technical_analysis_server(candles),
        "portfolio": build_portfolio_server(
            executions, risk, candles_port=candles, theme_taxonomy=theme_taxonomy
        ),
        "risk": build_risk_server(risk),
        "broker-read": build_broker_read_server(broker),
        "broker-write": build_broker_write_server(broker, settings=settings),
    }
    return Harness(
        candles=candles,
        executions=executions,
        risk=risk,
        broker=broker,
        settings=settings,
        servers=servers,
    )
