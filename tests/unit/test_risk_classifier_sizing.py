"""Classifieur de risque (sheet §7-9) et sizing (sheet §10-11, 31, 34)."""

from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from domain.enums import Direction, VolatilityState
from domain.models import (
    InstrumentMetadata,
    Money,
    Pair,
    Price,
    StrategyVersionSet,
    TradeProposal,
)
from engines.risk import (
    RiskEngineConfig,
    calculate_position_size,
    classify_risk_pct,
    combined_quality_score,
    stop_modification_allowed,
)

D = Decimal
CONFIG = RiskEngineConfig()
VERSIONS = StrategyVersionSet(fundamental="1.0.0", technical="1.0.0", risk="1.0.0")
EQUITY = Money.of(D(100000), "EUR")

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
        "strategy_versions": VERSIONS,
    }
    base.update(overrides)
    return TradeProposal(**base)  # type: ignore[arg-type]


class TestQualityBands:
    """sheet §9 : 0-59 NO_TRADE ; 60-74 -> 0,5 ; 75-89 -> 0,75 ; 90+ -> 1 %."""

    @pytest.mark.parametrize(
        ("score", "expected"),
        [
            (0, None),
            (59, None),
            (60, D("0.5")),
            (74, D("0.5")),
            (75, D("0.75")),
            (89, D("0.75")),
            (90, D("1.0")),
            (100, D("1.0")),
        ],
    )
    def test_band_mapping(self, score: int, expected: Decimal | None) -> None:
        result = classify_risk_pct(
            proposal(quality_score=score), computed_rr=D("2.5"), config=CONFIG
        )

        assert result == expected

    def test_max_level_requires_rr_near_two(self) -> None:
        """sheet §7.3 : le 1 % exige un R/R proche ou superieur a 2."""
        result = classify_risk_pct(proposal(quality_score=95), computed_rr=D("1.8"), config=CONFIG)

        assert result == D("0.75")

    @pytest.mark.parametrize(
        ("volatility", "expected"),
        [
            (VolatilityState.LOW, D("1.0")),
            (VolatilityState.NORMAL, D("1.0")),
            (VolatilityState.HIGH, D("0.75")),
            (VolatilityState.EXTREME, D("0.5")),
        ],
    )
    def test_volatility_caps(self, volatility: VolatilityState, expected: Decimal) -> None:
        """sheet §7-8 : la volatilite plafonne le niveau."""
        result = classify_risk_pct(
            proposal(quality_score=95, volatility_state=volatility),
            computed_rr=D("2.5"),
            config=CONFIG,
        )

        assert result == expected

    def test_event_cap_min_policy(self) -> None:
        config = RiskEngineConfig(event_risk_policy="CAP_MIN")

        result = classify_risk_pct(
            proposal(quality_score=95, imminent_high_impact_event=True),
            computed_rr=D("2.5"),
            config=config,
        )

        assert result == D("0.5")

    def test_aggregation_min_takes_the_weakest_leg(self) -> None:
        score = combined_quality_score(
            proposal(fundamental_score=95, technical_score=62), config=CONFIG
        )

        assert score == 62

    def test_aggregation_mean(self) -> None:
        config = RiskEngineConfig(quality_aggregation="mean")

        score = combined_quality_score(
            proposal(fundamental_score=90, technical_score=71), config=config
        )

        assert score == 81  # arrondi demi-superieur

    def test_missing_scores_yield_none(self) -> None:
        assert combined_quality_score(proposal(), config=CONFIG) is None

    @settings(max_examples=200, deadline=None, derandomize=True)
    @given(
        score=st.integers(min_value=0, max_value=100),
        rr=st.decimals(min_value="1.5", max_value="10", places=2, allow_nan=False),
        volatility=st.sampled_from([None, *VolatilityState]),
        event=st.booleans(),
    )
    def test_never_an_intermediate_percentage(
        self, score: int, rr: Decimal, volatility: VolatilityState | None, event: bool
    ) -> None:
        """RISK-003 / PLAN §49 : jamais de pourcentage invente."""
        result = classify_risk_pct(
            proposal(
                quality_score=score,
                volatility_state=volatility,
                imminent_high_impact_event=event,
            ),
            computed_rr=rr,
            config=RiskEngineConfig(event_risk_policy="CAP_MIN"),
        )

        assert result in {None, D("0.5"), D("0.75"), D("1.0")}


class TestSizing:
    def test_sheet_example_100k_at_075_with_50_pips(self) -> None:
        """sheet §10 : 100 000, 0,75 %, 50 pips -> SL touche ~= -750."""
        config_no_buffer = RiskEngineConfig(slippage_buffer_ratio=D(0))

        result = calculate_position_size(
            equity=EQUITY,
            risk_pct=D("0.75"),
            entry=Price(D("1.0820")),
            stop=Price(D("1.0770")),
            instrument=EUR_USD,
            slippage_buffer_ratio=config_no_buffer.slippage_buffer_ratio,
        )

        assert result.units == D(150000)
        assert result.risk_amount == Money.of(D(750), "EUR")
        assert result.estimated_loss_at_stop == Money.of(D("750.00000"), "EUR")

    def test_slippage_buffer_reduces_the_size(self) -> None:
        """sheet §31 : la marge de securite reduit la taille, jamais le budget."""
        result = calculate_position_size(
            equity=EQUITY,
            risk_pct=D("0.75"),
            entry=Price(D("1.0820")),
            stop=Price(D("1.0770")),
            instrument=EUR_USD,
            slippage_buffer_ratio=D("0.05"),
        )

        assert result.units == D(142857)  # 750 / (0.0050 x 1.05), arrondi bas
        assert result.estimated_loss_at_stop.amount < result.risk_amount.amount

    def test_rounding_is_always_down(self) -> None:
        stepped = InstrumentMetadata(
            pair=Pair("EUR_USD"),
            pip_size=D("0.0001"),
            unit_step=D(1000),
            min_units=D(1000),
            quote_to_account_rate=D(1),
            account_currency="EUR",
        )

        result = calculate_position_size(
            equity=EQUITY,
            risk_pct=D("0.75"),
            entry=Price(D("1.0820")),
            stop=Price(D("1.0770")),
            instrument=stepped,
            slippage_buffer_ratio=D("0.05"),
        )

        assert result.units == D(142000)

    def test_quote_currency_conversion_is_deterministic(self) -> None:
        """USD_JPY sur compte USD : conversion JPY -> USD explicite et exacte."""
        usd_jpy = InstrumentMetadata(
            pair=Pair("USD_JPY"),
            pip_size=D("0.01"),
            quote_to_account_rate=D("0.00625"),  # 1 JPY = 1/160 USD, exact
            account_currency="USD",
        )

        result = calculate_position_size(
            equity=Money.of(D(100000), "USD"),
            risk_pct=D("1.0"),
            entry=Price(D("160.00")),
            stop=Price(D("159.50")),
            instrument=usd_jpy,
            slippage_buffer_ratio=D(0),
        )

        # 1000 USD / (0.50 JPY x 0.00625 USD/JPY) = 320 000 unites.
        assert result.units == D(320000)
        assert result.estimated_loss_at_stop == Money.of(D("1000.00000"), "USD")

    def test_stop_equal_to_entry_refused(self) -> None:
        with pytest.raises(ValueError, match="stop egal"):
            calculate_position_size(
                equity=EQUITY,
                risk_pct=D("0.5"),
                entry=Price(D("1.0820")),
                stop=Price(D("1.0820")),
                instrument=EUR_USD,
                slippage_buffer_ratio=D(0),
            )

    def test_account_currency_mismatch_refused(self) -> None:
        with pytest.raises(ValueError, match="devise du compte"):
            calculate_position_size(
                equity=Money.of(D(100000), "USD"),
                risk_pct=D("0.5"),
                entry=Price(D("1.0820")),
                stop=Price(D("1.0770")),
                instrument=EUR_USD,
                slippage_buffer_ratio=D(0),
            )

    def test_size_below_instrument_minimum_refused(self) -> None:
        chunky = InstrumentMetadata(
            pair=Pair("EUR_USD"),
            pip_size=D("0.0001"),
            unit_step=D(100000),
            min_units=D(200000),
            quote_to_account_rate=D(1),
            account_currency="EUR",
        )

        with pytest.raises(ValueError, match="sous le minimum"):
            calculate_position_size(
                equity=EQUITY,
                risk_pct=D("0.5"),
                entry=Price(D("1.0820")),
                stop=Price(D("1.0770")),
                instrument=chunky,
                slippage_buffer_ratio=D(0),
            )

    @settings(max_examples=100, deadline=None, derandomize=True)
    @given(
        pct=st.sampled_from([D("0.5"), D("0.75"), D("1.0")]),
        stop_pips=st.integers(min_value=5, max_value=300),
        buffer=st.decimals(min_value=0, max_value="0.2", places=2, allow_nan=False),
    )
    def test_loss_at_stop_never_exceeds_the_budget(
        self, pct: Decimal, stop_pips: int, buffer: Decimal
    ) -> None:
        """RISK-011 : l'arrondi bas garantit perte nominale <= budget."""
        entry = Price(D("1.1000"))
        stop = Price(D("1.1000") - D(stop_pips) * D("0.0001"))

        result = calculate_position_size(
            equity=EQUITY,
            risk_pct=pct,
            entry=entry,
            stop=stop,
            instrument=EUR_USD,
            slippage_buffer_ratio=buffer,
        )

        assert result.estimated_loss_at_stop.amount <= result.risk_amount.amount


class TestStopModification:
    """sheet §34 / RISK-014."""

    def test_long_widening_refused(self) -> None:
        assert not stop_modification_allowed(
            direction=Direction.LONG,
            initial_stop=Price(D("1.0770")),
            new_stop=Price(D("1.0700")),
        )

    def test_long_tightening_and_breakeven_allowed(self) -> None:
        assert stop_modification_allowed(
            direction=Direction.LONG,
            initial_stop=Price(D("1.0770")),
            new_stop=Price(D("1.0800")),
        )
        assert stop_modification_allowed(
            direction=Direction.LONG,
            initial_stop=Price(D("1.0770")),
            new_stop=Price(D("1.0770")),
        )

    def test_short_widening_refused(self) -> None:
        assert not stop_modification_allowed(
            direction=Direction.SHORT,
            initial_stop=Price(D("1.0870")),
            new_stop=Price(D("1.0900")),
        )

    def test_short_tightening_allowed(self) -> None:
        assert stop_modification_allowed(
            direction=Direction.SHORT,
            initial_stop=Price(D("1.0870")),
            new_stop=Price(D("1.0840")),
        )
