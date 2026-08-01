"""Service du Risk Engine (bascule de journee, persistance, escalade) et
registre de regles (synchronisation avec la matrice documentaire)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from domain.enums import Direction, RiskLockState
from domain.models import (
    InstrumentMetadata,
    Money,
    Pair,
    PortfolioContext,
    Price,
    StrategyVersionSet,
    TradeProposal,
)
from engines.risk import CODE_TO_RULE, RULES, RiskEngineConfig
from infrastructure.risk import (
    InMemoryRiskEvaluationRepository,
    InMemoryRiskStateRepository,
    RiskService,
)
from tests.fixtures.session_context import ConformingSessionSource

D = Decimal
NOW = datetime(2026, 8, 3, 9, 0, tzinfo=UTC)
VERSIONS = StrategyVersionSet(fundamental="1.0.0", technical="1.0.0", risk="1.0.0")
EUR_USD = InstrumentMetadata(
    pair=Pair("EUR_USD"),
    pip_size=D("0.0001"),
    quote_to_account_rate=D(1),
    account_currency="EUR",
)


def proposal(**overrides: object) -> TradeProposal:
    base: dict[str, object] = {
        "pair": Pair("EUR_USD"),
        "direction": Direction.LONG,
        "entry": Price(D("1.0820")),
        "stop": Price(D("1.0770")),
        "target": Price(D("1.0920")),
        "quality_score": 95,
        "strategy_versions": VERSIONS,
    }
    base.update(overrides)
    return TradeProposal(**base)  # type: ignore[arg-type]


@pytest.fixture
def evaluations() -> InMemoryRiskEvaluationRepository:
    return InMemoryRiskEvaluationRepository()


@pytest.fixture
def service(evaluations: InMemoryRiskEvaluationRepository) -> RiskService:
    return RiskService(
        InMemoryRiskStateRepository(),
        evaluations,
        config=RiskEngineConfig(),
        reference_equity=Money.of(D(100000), "EUR"),
        session_source=ConformingSessionSource(),
    )


class TestService:
    async def test_lazy_daily_rollover_preserves_positions(self, service: RiskService) -> None:
        await service.order_placed(order_id="a", risk_pct=D("1.0"), now=NOW)
        await service.order_filled(order_id="a", now=NOW)

        state = await service.current_state(now=NOW + timedelta(days=1))

        assert state.business_date == (NOW + timedelta(days=1)).date()
        assert state.open_positions == 1
        assert state.new_trades_today == 0
        assert state.daily_risk_reserved.amount == 0

    async def test_every_evaluation_is_persisted_even_rejections(
        self, service: RiskService, evaluations: InMemoryRiskEvaluationRepository
    ) -> None:
        """sheet §52 : approbations ET refus journalises."""
        await service.evaluate(proposal(), instrument=EUR_USD, now=NOW)
        await service.evaluate(proposal(quality_score=10), instrument=EUR_USD, now=NOW)

        assert len(evaluations.evaluations) == 2
        assert evaluations.evaluations[0].approved is True
        assert evaluations.evaluations[1].approved is False

    async def test_state_mismatch_engages_the_kill_switch(self, service: RiskService) -> None:
        """sheet §57 : incoherence -> kill switch, puis tout est refuse."""
        first = await service.evaluate(
            proposal(),
            portfolio=PortfolioContext(open_positions=2),
            instrument=EUR_USD,
            now=NOW,
        )
        assert first.reason == "STATE_MISMATCH"

        state = await service.current_state(now=NOW)
        assert state.lock_state is RiskLockState.KILL_SWITCH

        second = await service.evaluate(proposal(), instrument=EUR_USD, now=NOW)
        assert second.reason == "KILL_SWITCH_ENGAGED"

    async def test_kill_switch_release_requires_explicit_call(self, service: RiskService) -> None:
        await service.set_kill_switch(engaged=True, reason="incident", now=NOW)
        await service.set_kill_switch(engaged=False, reason="valide", now=NOW)

        state = await service.current_state(now=NOW)

        assert state.lock_state is RiskLockState.ACTIVE

    async def test_reference_equity_is_frozen_for_the_day(self, service: RiskService) -> None:
        """RISK-030 : le budget vient de l'etat, jamais d'une equity courante."""
        state = await service.current_state(now=NOW)

        assert state.daily_risk_limit.amount == D(2000)
        evaluation = await service.evaluate(proposal(), instrument=EUR_USD, now=NOW)
        assert evaluation.risk_amount is not None
        assert evaluation.risk_amount.amount == D(1000)


class TestConfigLockdown:
    """RISK-023 : la surface de configuration ne permet aucune violation."""

    @pytest.mark.parametrize(
        "field",
        [
            "martingale_allowed",
            "averaging_down_allowed",
            "pyramiding_allowed",
            "risk_engine_override_allowed",
        ],
    )
    def test_prohibitions_cannot_be_enabled(self, field: str) -> None:
        with pytest.raises(ValidationError):
            RiskEngineConfig(**{field: True})

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("daily_risk_limit_pct", D("5.0")),
            ("trade_risk_max_pct", D("2.0")),
            ("max_new_trades_per_day", 10),
            ("max_open_positions", 8),
            ("min_reward_risk_ratio", D("1.0")),
        ],
    )
    def test_hard_caps_cannot_be_overridden(self, field: str, value: object) -> None:
        with pytest.raises(ValidationError, match=r"RISK-023|non negociable"):
            RiskEngineConfig(**{field: value})

    def test_win_lock_cannot_be_disabled(self) -> None:
        with pytest.raises(ValidationError):
            RiskEngineConfig(lock_after_any_closed_win=False)


class TestRuleRegistry:
    MATRIX = (
        Path(__file__).resolve().parents[2] / "docs" / "architecture" / ("business-rules-matrix.md")
    )

    def test_every_rule_appears_in_the_matrix_document(self) -> None:
        """Le registre executable et la matrice documentaire restent lies."""
        content = self.MATRIX.read_text(encoding="utf-8")

        for rule_id in RULES:
            assert rule_id in content, f"regle absente de la matrice : {rule_id}"

    def test_every_matrix_risk_id_exists_in_the_registry(self) -> None:
        import re

        content = self.MATRIX.read_text(encoding="utf-8")
        documented = set(re.findall(r"RISK-\d{3}", content))

        assert documented == set(RULES)

    def test_every_rejection_code_maps_to_a_registered_rule(self) -> None:
        for code, rule_id in CODE_TO_RULE.items():
            assert rule_id in RULES, f"code {code} vise une regle inconnue {rule_id}"

    def test_rule_ids_are_stable_and_well_formed(self) -> None:
        for rule_id, rule in RULES.items():
            assert rule_id == rule.rule_id
            assert rule_id.startswith("RISK-")
            assert rule.statement
            assert rule.source
