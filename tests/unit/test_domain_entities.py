"""Objets fondamentaux (MASTER sections 16 et 36).

Phase 1 : on verifie les contrats, pas des regles metier (aucun seuil de
risque n'est encore implemente).
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from domain.enums import (
    AnalysisQuality,
    DecisionType,
    Direction,
    EntryTimingQuality,
    ExecutionQuality,
    LessonStatus,
    PositionState,
    RiskLockState,
    SetupState,
    SizingQuality,
    StopQuality,
    StrategyArea,
    StrategyVersionStatus,
    TargetQuality,
    TradeOutcome,
)
from domain.models import (
    HermesDecision,
    Lesson,
    Money,
    Pair,
    Position,
    PostTradeReport,
    Price,
    RiskState,
    Setup,
    StrategyVersion,
    StrategyVersionSet,
)

VERSIONS = StrategyVersionSet(fundamental="1.0.0", technical="1.0.0", risk="1.0.0")
SHA = "a" * 64


def test_every_entity_carries_the_mandatory_metadata() -> None:
    """MASTER section 16 : id, created_at, updated_at, version, source, correlation_id."""
    correlation_id = uuid4()
    setup = Setup(
        source="technical-agent",
        correlation_id=correlation_id,
        pair=Pair("EUR_USD"),
        direction=Direction.LONG,
        strategy_versions=VERSIONS,
    )

    assert setup.id is not None
    assert setup.version == 1
    assert setup.source == "technical-agent"
    assert setup.correlation_id == correlation_id
    assert setup.created_at.tzinfo == UTC
    assert setup.updated_at.tzinfo == UTC
    assert setup.schema_version == "1.0.0"


def test_setup_starts_as_discovered() -> None:
    setup = Setup(
        source="hermes",
        pair=Pair("GBP_USD"),
        direction=Direction.SHORT,
        strategy_versions=VERSIONS,
    )

    assert setup.state is SetupState.DISCOVERED


def test_decision_records_the_strategy_versions_used() -> None:
    """MASTER section 20 : un trade doit rester reconstructible des mois plus tard."""
    decision = HermesDecision(
        source="hermes",
        decision=DecisionType.TRADE,
        pair=Pair("EUR_USD"),
        direction=Direction.LONG,
        strategy_versions=VERSIONS,
        entry=Price(Decimal("1.0820")),
        stop=Price(Decimal("1.0770")),
        target=Price(Decimal("1.0920")),
        rr=Decimal("2.0"),
        confidence=0.87,
    )

    assert decision.strategy_versions.risk == "1.0.0"
    assert decision.decision is DecisionType.TRADE


def test_wait_and_no_trade_are_valid_decisions() -> None:
    """FONCTIONNEMENT section 51 : ne pas trader est un resultat normal."""
    for kind in (DecisionType.WAIT, DecisionType.NO_TRADE):
        decision = HermesDecision(source="hermes", decision=kind, strategy_versions=VERSIONS)
        assert decision.decision is kind
        assert decision.entry is None


def test_confidence_is_bounded() -> None:
    with pytest.raises(ValidationError):
        HermesDecision(
            source="hermes",
            decision=DecisionType.TRADE,
            strategy_versions=VERSIONS,
            confidence=1.5,
        )


def test_unknown_field_is_refused() -> None:
    """Validation stricte des contrats (MASTER section 29)."""
    with pytest.raises(ValidationError):
        HermesDecision(
            source="hermes",
            decision=DecisionType.WAIT,
            strategy_versions=VERSIONS,
            leverage=30,  # type: ignore[call-arg]
        )


def test_risk_state_uses_money_not_float() -> None:
    state = RiskState(
        source="risk-engine",
        business_date=date(2026, 8, 1),
        reference_equity=Money.of("100000", "EUR"),
        daily_risk_limit=Money.of("2000", "EUR"),
        daily_risk_reserved=Money.of("750", "EUR"),
        daily_realized_loss=Money.of("0", "EUR"),
        reset_at=datetime(2026, 8, 1, tzinfo=UTC),
    )

    assert state.lock_state is RiskLockState.ACTIVE
    assert state.daily_risk_limit.amount == Decimal("2000")
    assert isinstance(state.reference_equity.amount, Decimal)


@pytest.mark.parametrize(
    ("state", "blocks"),
    [
        (RiskLockState.ACTIVE, False),
        (RiskLockState.WAITING, False),
        (RiskLockState.LOCKED_WIN, True),
        (RiskLockState.LOCKED_TWO_LOSSES, True),
        (RiskLockState.KILL_SWITCH, True),
    ],
)
def test_lock_states_block_new_trades(state: RiskLockState, blocks: bool) -> None:
    assert state.blocks_new_trades is blocks


def test_position_defaults_to_pending() -> None:
    position = Position(source="execution-gateway", pair=Pair("USD_JPY"), direction=Direction.SHORT)

    assert position.state is PositionState.PENDING
    assert position.quantity == Decimal(0)


def test_post_trade_report_separates_outcome_from_decision_quality() -> None:
    """MASTER section 4.5 : une bonne decision peut perdre."""
    report = PostTradeReport(
        source="post-trade",
        position_id=uuid4(),
        outcome=TradeOutcome.LOSS,
        decision_quality=86,
        fundamental=AnalysisQuality.CORRECT,
        technical=AnalysisQuality.CORRECT,
        entry_timing=EntryTimingQuality.GOOD,
        stop_quality=StopQuality.TOO_TIGHT,
        target_quality=TargetQuality.GOOD,
        sizing_quality=SizingQuality.GOOD,
        execution_quality=ExecutionQuality.GOOD,
    )

    assert report.outcome is TradeOutcome.LOSS
    assert report.decision_quality == 86


def test_lesson_starts_as_observation_with_no_authority() -> None:
    """MASTER section 18 : un seul trade ne modifie jamais une strategie."""
    lesson = Lesson(
        source="post-trade",
        strategy_area=StrategyArea.TECHNICAL,
        pattern="stop < 0.6 ATR derriere la zone en forte volatilite",
    )

    assert lesson.status is LessonStatus.OBSERVATION
    assert lesson.sample_size == 0
    assert lesson.confidence == 0.0


def test_strategy_version_requires_document_hash() -> None:
    version = StrategyVersion(
        source="phase-0",
        area=StrategyArea.RISK,
        strategy_version="1.0.0",
        document_path="docs/strategie/sheet.md",
        document_sha256=SHA,
        effective_from=datetime(2026, 8, 1, tzinfo=UTC),
    )

    assert version.status is StrategyVersionStatus.DRAFT

    with pytest.raises(ValidationError):
        StrategyVersion(
            source="phase-0",
            area=StrategyArea.RISK,
            strategy_version="1.0",
            document_path="docs/strategie/sheet.md",
            document_sha256="pas-un-hash",
            effective_from=datetime(2026, 8, 1, tzinfo=UTC),
        )
