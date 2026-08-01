"""Fixtures partagees des tests d'execution (phase 5)."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from pydantic import SecretStr

from domain.enums import Direction, OrderSide
from domain.models import (
    ApprovalToken,
    ExecutionRequest,
    InstrumentMetadata,
    Money,
    Pair,
    Price,
    StrategyVersionSet,
    TradeProposal,
)
from domain.services.approval import issue_approval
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
from tests.fixtures.session_context import ConformingSessionSource

D = Decimal
NOW = datetime(2026, 8, 3, 9, 0, tzinfo=UTC)
PAIR = Pair("EUR_USD")
SIGNING_KEY = SecretStr("cle-de-test-hmac")
OTHER_KEY = SecretStr("autre-cle-hmac")
VERSIONS = StrategyVersionSet(fundamental="1.0.0", technical="1.0.0", risk="1.0.0")

ENTRY = Price(D("1.0820"))
STOP = Price(D("1.0770"))
TARGET = Price(D("1.0920"))

INSTRUMENT = InstrumentMetadata(
    pair=PAIR,
    pip_size=D("0.0001"),
    quote_to_account_rate=D(1),
    account_currency="EUR",
)


def make_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "_env_file": None,
        "environment": "test",
        "trading_mode": "DEMO_AUTONOMOUS",
        "execution_signing_key": SIGNING_KEY,
        "database_url": "postgresql+asyncpg://test:test@127.0.0.1:1/test",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def make_proposal(**overrides: object) -> TradeProposal:
    base: dict[str, object] = {
        "decision_id": uuid4(),
        "pair": PAIR,
        "direction": Direction.LONG,
        "entry": ENTRY,
        "stop": STOP,
        "target": TARGET,
        "quality_score": 95,
        "strategy_versions": VERSIONS,
    }
    base.update(overrides)
    return TradeProposal(**base)


def make_approval(
    *,
    secret: SecretStr = SIGNING_KEY,
    issued_at: datetime = NOW,
    ttl_seconds: int = 300,
    max_quantity: Decimal = D(100000),
    entry_tolerance: Decimal = D("0.0010"),
    decision_id: object = None,
    **overrides: object,
) -> ApprovalToken:
    """Jeton signe, directement utilisable par le Gateway."""
    token = issue_approval(
        decision_id=decision_id or uuid4(),  # type: ignore[arg-type]
        evaluation_id=uuid4(),
        pair=PAIR,
        direction=Direction.LONG,
        max_quantity=max_quantity,
        entry=ENTRY,
        stop=STOP,
        target=TARGET,
        risk_pct=D("1.0"),
        issued_at=issued_at,
        ttl_seconds=ttl_seconds,
        entry_tolerance=entry_tolerance,
        secret=secret,
    )
    return token.model_copy(update=overrides) if overrides else token


def make_request(approval: ApprovalToken, **overrides: object) -> ExecutionRequest:
    base: dict[str, object] = {
        "decision_id": approval.decision_id,
        "approval": approval,
        "pair": approval.pair,
        "side": OrderSide.BUY,
        "quantity": approval.max_quantity,
        "requested_price": ENTRY,
        "stop": approval.stop,
        "target": approval.target,
    }
    base.update(overrides)
    return ExecutionRequest(**base)


class Harness:
    """Assemblage complet Gateway + Risk + MockBroker, en memoire."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        broker_config: MockBrokerConfig | None = None,
        signing_key: SecretStr | None = SIGNING_KEY,
    ) -> None:
        self.settings = settings or make_settings()
        self.broker = MockBroker(balance=Money.of(D(100000), "EUR"), config=broker_config)
        self.broker.set_price(PAIR, ENTRY.value)
        self.repository = InMemoryExecutionRepository()
        self.risk = RiskService(
            InMemoryRiskStateRepository(),
            InMemoryRiskEvaluationRepository(),
            config=RiskEngineConfig(),
            reference_equity=Money.of(D(100000), "EUR"),
            signing_key=signing_key,
            # Journee conforme : ces tests parlent du Gateway, pas de la
            # routine du matin. Sans source, le Risk Engine refuserait tout.
            session_source=ConformingSessionSource(),
        )
        self.gateway = ExecutionGateway(
            self.repository, self.broker, self.risk, settings=self.settings
        )
        self.reconciliation = ReconciliationService(self.repository, self.broker, self.risk)

    async def approved_request(self, **overrides: object) -> ExecutionRequest:
        """Passe par le Risk Engine pour obtenir un vrai jeton."""
        evaluation = await self.risk.evaluate(make_proposal(), instrument=INSTRUMENT, now=NOW)
        assert evaluation.approval is not None
        return make_request(evaluation.approval, **overrides)
