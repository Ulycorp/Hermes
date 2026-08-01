"""Evaluation des propositions : la suite de scenarios de PLAN section 59.

Couvre les cas obligatoires : 0,5 / 0,75 / 1 % ; >1 % impossible ; 2 % daily ;
2 trades max ; 3 positions ; 1 gain ; 1 SL ; 2 SL ; positions overnight ;
risque pending ; R/R 1,49 / 1,50 ; incoherence broker ; evenement duplique
(couvert dans test_risk_state) ; plus expiration, fraicheur, exposition devise
et plafond portefeuille.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from domain.enums import Direction, RiskLockState, VolatilityState
from domain.models import (
    InstrumentMetadata,
    Money,
    OpenPositionRisk,
    Pair,
    PortfolioContext,
    Price,
    StrategyVersionSet,
    TradeProposal,
)
from engines.risk import (
    RiskEngineConfig,
    evaluate_trade,
    register_order_filled,
    register_order_placed,
    register_position_closed,
    start_business_day,
)
from engines.risk.versions import RISK_ENGINE_VERSION

D = Decimal
CONFIG = RiskEngineConfig()
NOW = datetime(2026, 8, 3, 9, 0, tzinfo=UTC)
VERSIONS = StrategyVersionSet(fundamental="1.0.0", technical="1.0.0", risk="1.0.0")
EQUITY = Money.of(D(100000), "EUR")
EUR_USD = InstrumentMetadata(
    pair=Pair("EUR_USD"),
    pip_size=D("0.0001"),
    quote_to_account_rate=D(1),
    account_currency="EUR",
)


def fresh_state():  # type: ignore[no-untyped-def]
    return start_business_day(None, business_date=date(2026, 8, 3), equity=EQUITY, config=CONFIG)


def money(amount: str | int) -> Money:
    return Money.of(D(amount), "EUR")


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


def evaluate(state, prop, **kwargs):  # type: ignore[no-untyped-def]
    kwargs.setdefault("instrument", EUR_USD)
    return evaluate_trade(state, prop, config=CONFIG, as_of=NOW, **kwargs)


class TestApprovals:
    def test_high_quality_gets_one_percent(self) -> None:
        evaluation = evaluate(fresh_state(), proposal(quality_score=95))

        assert evaluation.approved is True
        assert evaluation.reason == "APPROVED_WITHIN_LIMITS"
        assert evaluation.risk_pct == D("1.0")
        assert evaluation.risk_amount == money(1000)
        assert evaluation.computed_rr == D(2)
        assert evaluation.daily_risk_after_trade_pct == D("1.0")
        assert evaluation.open_positions_after_trade == 1
        assert evaluation.position_size is not None

    def test_good_quality_gets_075(self) -> None:
        evaluation = evaluate(fresh_state(), proposal(quality_score=80))

        assert evaluation.risk_pct == D("0.75")

    def test_medium_quality_gets_05(self) -> None:
        evaluation = evaluate(fresh_state(), proposal(quality_score=65))

        assert evaluation.risk_pct == D("0.5")

    def test_no_input_can_yield_more_than_one_percent(self) -> None:
        """>1 % : aucun chemin d'entree ne le permet (RISK-002)."""
        evaluation = evaluate(
            fresh_state(),
            proposal(quality_score=100, rr=D(99), target=Price(D("1.2000"))),
        )

        assert evaluation.risk_pct == D("1.0")

    def test_sheet_20_remaining_budget_caps_at_the_per_trade_max(self) -> None:
        """sheet §20 : reste 1,25 % -> le trade suivant plafonne a 1 %."""
        state = register_order_placed(
            fresh_state(), order_id="a", risk_pct=D("0.75"), config=CONFIG, at=NOW
        )

        evaluation = evaluate(state, proposal(quality_score=95))

        assert evaluation.approved is True
        assert evaluation.risk_pct == D("1.0")
        assert evaluation.daily_risk_after_trade_pct == D("1.75")

    def test_budget_ceiling_downgrades_without_inventing_levels(self) -> None:
        """Reste 1,0 % apres un SL a 1 % : le second trade peut aller a 1 % (sheet §22)."""
        state = register_order_placed(
            fresh_state(), order_id="t1", risk_pct=D("1.0"), config=CONFIG, at=NOW
        )
        state = register_order_filled(state, order_id="t1", config=CONFIG, at=NOW)
        state = register_position_closed(
            state, position_id="t1", realized_pnl=money(-1000), config=CONFIG, at=NOW
        )

        evaluation = evaluate(state, proposal(quality_score=95))

        assert evaluation.approved is True
        assert evaluation.risk_pct == D("1.0")

    def test_after_a_small_loss_the_cap_is_still_one_percent(self) -> None:
        """sheet §23 et §36 : jamais plus de 1 %, meme avec 1,5 % restant."""
        state = register_order_placed(
            fresh_state(), order_id="t1", risk_pct=D("0.5"), config=CONFIG, at=NOW
        )
        state = register_order_filled(state, order_id="t1", config=CONFIG, at=NOW)
        state = register_position_closed(
            state, position_id="t1", realized_pnl=money(-500), config=CONFIG, at=NOW
        )

        evaluation = evaluate(state, proposal(quality_score=100))

        assert evaluation.risk_pct == D("1.0")


class TestDailyLocks:
    def test_closed_win_rejects_new_trades(self) -> None:
        state = register_position_closed(
            fresh_state(), position_id="w", realized_pnl=money(500), config=CONFIG, at=NOW
        )

        evaluation = evaluate(state, proposal())

        assert evaluation.approved is False
        assert evaluation.reason == "DAILY_LOCKED_WIN"
        assert "RISK-006" in evaluation.failed_rules

    def test_win_lock_applies_even_with_budget_and_slots_left(self) -> None:
        """sheet §24 : 0,5 % gagnant au premier trade -> journee terminee."""
        state = register_order_placed(
            fresh_state(), order_id="t1", risk_pct=D("0.5"), config=CONFIG, at=NOW
        )
        state = register_order_filled(state, order_id="t1", config=CONFIG, at=NOW)
        state = register_position_closed(
            state, position_id="t1", realized_pnl=money(400), config=CONFIG, at=NOW
        )

        evaluation = evaluate(state, proposal())

        assert evaluation.reason == "DAILY_LOCKED_WIN"

    def test_one_loss_still_allows_a_second_trade(self) -> None:
        state = register_order_placed(
            fresh_state(), order_id="t1", risk_pct=D("1.0"), config=CONFIG, at=NOW
        )
        state = register_order_filled(state, order_id="t1", config=CONFIG, at=NOW)
        state = register_position_closed(
            state, position_id="t1", realized_pnl=money(-1000), config=CONFIG, at=NOW
        )

        evaluation = evaluate(state, proposal())

        assert evaluation.approved is True

    def test_two_losses_reject(self) -> None:
        state = fresh_state()
        for index in range(2):
            state = register_position_closed(
                state, position_id=f"l{index}", realized_pnl=money(-300), config=CONFIG, at=NOW
            )

        evaluation = evaluate(state, proposal())

        assert evaluation.reason == "DAILY_LOCKED_TWO_LOSSES"
        assert "RISK-008" in evaluation.failed_rules

    def test_kill_switch_rejects(self) -> None:
        from engines.risk import engage_kill_switch

        state = engage_kill_switch(fresh_state(), reason="incident", config=CONFIG, at=NOW)

        evaluation = evaluate(state, proposal())

        assert evaluation.reason == "KILL_SWITCH_ENGAGED"
        assert "RISK-021" in evaluation.failed_rules


class TestCounters:
    def test_two_trades_reached_rejects_the_third(self) -> None:
        """sheet §19 : A 1 % + B 1 % le meme jour, C interdit."""
        state = fresh_state()
        for order in ("a", "b"):
            state = register_order_placed(
                state, order_id=order, risk_pct=D("1.0"), config=CONFIG, at=NOW
            )

        evaluation = evaluate(state, proposal())

        assert evaluation.reason == "MAX_NEW_TRADES_REACHED"
        assert "RISK-004" in evaluation.failed_rules

    def test_slot_rule_is_independent_of_leftover_budget(self) -> None:
        """sheet §23 : 2 trades a 0,5 % -> plus de trade malgre 1 % restant."""
        state = fresh_state()
        for order in ("a", "b"):
            state = register_order_placed(
                state, order_id=order, risk_pct=D("0.5"), config=CONFIG, at=NOW
            )

        evaluation = evaluate(state, proposal())

        assert evaluation.reason == "MAX_NEW_TRADES_REACHED"

    def test_three_open_positions_reject(self) -> None:
        state = fresh_state()
        for order in ("a", "b", "c"):
            state = register_order_filled(state, order_id=order, config=CONFIG, at=NOW)

        evaluation = evaluate(state, proposal())

        assert evaluation.reason == "MAX_OPEN_POSITIONS_REACHED"
        assert "RISK-005" in evaluation.failed_rules

    def test_overnight_positions_consume_position_slots_not_trade_slots(self) -> None:
        """sheet §25 : 2 positions heritees -> 1 seul nouveau trade possible."""
        day1 = fresh_state()
        for order in ("a", "b"):
            day1 = register_order_placed(
                day1, order_id=order, risk_pct=D("1.0"), config=CONFIG, at=NOW
            )
            day1 = register_order_filled(day1, order_id=order, config=CONFIG, at=NOW)
        day2 = start_business_day(
            day1, business_date=date(2026, 8, 4), equity=EQUITY, config=CONFIG
        )
        assert day2.new_trades_today == 0

        first = evaluate(day2, proposal())
        assert first.approved is True

        day2 = register_order_placed(day2, order_id="c", risk_pct=D("1.0"), config=CONFIG, at=NOW)
        day2 = register_order_filled(day2, order_id="c", config=CONFIG, at=NOW)
        second = evaluate(day2, proposal())

        assert second.reason == "MAX_OPEN_POSITIONS_REACHED"

    def test_pending_order_reserves_budget_for_the_evaluation(self) -> None:
        """Cas obligatoire « pending risk » : 1 % + 0,75 % reserves -> 0,25 %."""
        state = register_order_placed(
            fresh_state(), order_id="a", risk_pct=D("1.0"), config=CONFIG, at=NOW
        )
        state = register_order_placed(
            state, order_id="b", risk_pct=D("0.75"), config=CONFIG, at=NOW
        )

        evaluation = evaluate(state, proposal())

        assert "DAILY_RISK_BUDGET_EXHAUSTED" in evaluation.rejected_codes
        assert "RISK-009" in evaluation.failed_rules


class TestHardGates:
    def test_rr_149_rejected_150_accepted(self) -> None:
        """Cas obligatoires R/R 1,49 et 1,50 (PLAN §59)."""
        below = evaluate(
            fresh_state(),
            proposal(stop=Price(D("1.0720")), target=Price(D("1.0969"))),  # 1.49
        )
        at_minimum = evaluate(
            fresh_state(),
            proposal(stop=Price(D("1.0720")), target=Price(D("1.0970"))),  # 1.50
        )

        assert below.approved is False
        assert below.reason == "RR_BELOW_MINIMUM"
        assert "RISK-010" in below.failed_rules
        assert below.computed_rr == D("1.49")
        assert at_minimum.approved is True
        assert at_minimum.computed_rr == D("1.50")

    def test_claimed_rr_is_never_trusted(self) -> None:
        """PLAN §51 : le moteur recalcule toujours ; le champ `rr` ment ici."""
        evaluation = evaluate(
            fresh_state(),
            proposal(rr=D("3.0"), target=Price(D("1.0880"))),  # geometrie : 1.2
        )

        assert evaluation.approved is False
        assert evaluation.reason == "RR_BELOW_MINIMUM"
        assert evaluation.computed_rr == D("1.2")

    def test_incoherent_geometry_rejected(self) -> None:
        evaluation = evaluate(
            fresh_state(),
            proposal(direction=Direction.SHORT),  # stop/target d'un LONG
        )

        assert evaluation.reason == "INVALID_GEOMETRY"
        assert "RISK-010" in evaluation.failed_rules

    def test_quality_below_minimum_rejected(self) -> None:
        evaluation = evaluate(fresh_state(), proposal(quality_score=40))

        assert evaluation.reason == "QUALITY_BELOW_MINIMUM"
        assert "RISK-022" in evaluation.failed_rules

    def test_missing_quality_inputs_rejected_not_guessed(self) -> None:
        evaluation = evaluate(fresh_state(), proposal(quality_score=None))

        assert evaluation.reason == "QUALITY_INPUT_MISSING"

    def test_expired_proposal_rejected(self) -> None:
        evaluation = evaluate(fresh_state(), proposal(expires_at=NOW - timedelta(minutes=1)))

        assert evaluation.reason == "PROPOSAL_EXPIRED"
        assert "RISK-025" in evaluation.failed_rules

    def test_stale_data_rejected_when_configured(self) -> None:
        config = RiskEngineConfig(max_data_age_seconds=300)

        evaluation = evaluate_trade(
            fresh_state(),
            proposal(data_as_of=NOW - timedelta(minutes=10)),
            config=config,
            as_of=NOW,
            instrument=EUR_USD,
        )

        assert evaluation.reason == "STALE_DATA"
        assert "RISK-026" in evaluation.failed_rules

    def test_event_risk_rejected_by_default_policy(self) -> None:
        evaluation = evaluate(fresh_state(), proposal(imminent_high_impact_event=True))

        assert evaluation.reason == "EVENT_RISK_IMMINENT"
        assert "RISK-015" in evaluation.failed_rules

    def test_spread_above_limit_rejected(self) -> None:
        config = RiskEngineConfig(max_spread={"EUR_USD": D("0.0002")})

        evaluation = evaluate_trade(
            fresh_state(),
            proposal(spread=D("0.0005")),
            config=config,
            as_of=NOW,
            instrument=EUR_USD,
        )

        assert evaluation.reason == "SPREAD_TOO_HIGH"
        assert "RISK-016" in evaluation.failed_rules

    def test_spread_check_skipped_without_limit(self) -> None:
        evaluation = evaluate(fresh_state(), proposal(spread=D("0.0005")))

        assert evaluation.checks["spread"] is None
        assert evaluation.approved is True

    def test_missing_instrument_metadata_rejects(self) -> None:
        evaluation = evaluate_trade(
            fresh_state(), proposal(), config=CONFIG, as_of=NOW, instrument=None
        )

        assert evaluation.reason == "INSTRUMENT_METADATA_MISSING"


class TestPortfolioChecks:
    def test_broker_mismatch_rejected(self) -> None:
        """Cas obligatoire « broker mismatch » (PLAN §59, sheet §57)."""
        state = register_order_filled(fresh_state(), order_id="a", config=CONFIG, at=NOW)

        evaluation = evaluate(state, proposal(), portfolio=PortfolioContext(open_positions=3))

        assert evaluation.approved is False
        assert evaluation.reason == "STATE_MISMATCH"
        assert "RISK-027" in evaluation.failed_rules

    def test_currency_exposure_cap(self) -> None:
        """sheet §28-29 : trois positions short USD = une seule exposition."""
        config = RiskEngineConfig(max_currency_risk_pct=D("2.0"))
        portfolio = PortfolioContext(
            open_positions=0,
            open_position_risks=[
                OpenPositionRisk(
                    position_id="p1",
                    pair=Pair("EUR_USD"),
                    direction=Direction.LONG,
                    risk_pct=D("1.0"),
                ),
                OpenPositionRisk(
                    position_id="p2",
                    pair=Pair("GBP_USD"),
                    direction=Direction.LONG,
                    risk_pct=D("1.0"),
                ),
            ],
        )

        evaluation = evaluate_trade(
            fresh_state(),
            proposal(pair=Pair("AUD_USD"), quality_score=95),
            config=config,
            as_of=NOW,
            portfolio=portfolio,
            instrument=EUR_USD.model_copy(update={"pair": Pair("AUD_USD")}),
        )

        # USD net = -1 -1 -1 = -3 > 2 % en valeur absolue.
        assert evaluation.reason == "CURRENCY_EXPOSURE_EXCEEDED"
        assert "RISK-018" in evaluation.failed_rules

    def test_currency_check_skipped_without_cap(self) -> None:
        evaluation = evaluate(
            fresh_state(), proposal(), portfolio=PortfolioContext(open_positions=0)
        )

        assert evaluation.checks["currency_exposure"] is None

    def test_portfolio_risk_cap(self) -> None:
        """sheet §27 : plafond global distinct, applique s'il est configure."""
        config = RiskEngineConfig(max_portfolio_risk_pct=D("2.5"))
        portfolio = PortfolioContext(
            open_positions=0,
            open_position_risks=[
                OpenPositionRisk(
                    position_id="p1",
                    pair=Pair("USD_CHF"),
                    direction=Direction.SHORT,
                    risk_pct=D("2.0"),
                )
            ],
        )

        evaluation = evaluate_trade(
            fresh_state(),
            proposal(quality_score=95),
            config=config,
            as_of=NOW,
            portfolio=portfolio,
            instrument=EUR_USD,
        )

        assert evaluation.reason == "PORTFOLIO_RISK_EXCEEDED"
        assert "RISK-019" in evaluation.failed_rules


class TestAudit:
    def test_every_evaluation_carries_the_full_audit_trail(self) -> None:
        evaluation = evaluate(fresh_state(), proposal())

        assert evaluation.proposal.pair == Pair("EUR_USD")
        assert evaluation.lock_state_before is RiskLockState.ACTIVE
        assert len(evaluation.config_fingerprint) == 64
        assert evaluation.engine_version == RISK_ENGINE_VERSION
        assert set(evaluation.checks) >= {
            "state_consistent",
            "daily_lock",
            "trade_slots",
            "position_slots",
            "budget_available",
            "geometry_valid",
            "rr_min",
            "quality",
            "sizing",
        }

    def test_all_failures_are_reported_in_priority_order(self) -> None:
        """Toutes les violations sont listees, la premiere fait le motif."""
        state = fresh_state()
        for index in range(2):
            state = register_position_closed(
                state, position_id=f"l{index}", realized_pnl=money(-800), config=CONFIG, at=NOW
            )

        evaluation = evaluate(state, proposal(quality_score=40, imminent_high_impact_event=True))

        assert evaluation.reason == "DAILY_LOCKED_TWO_LOSSES"
        assert evaluation.rejected_codes.index("DAILY_LOCKED_TWO_LOSSES") < (
            evaluation.rejected_codes.index("EVENT_RISK_IMMINENT")
        )
        assert "QUALITY_BELOW_MINIMUM" in evaluation.rejected_codes

    def test_volatility_extreme_caps_the_level(self) -> None:
        evaluation = evaluate(
            fresh_state(),
            proposal(quality_score=95, volatility_state=VolatilityState.EXTREME),
        )

        assert evaluation.approved is True
        assert evaluation.risk_pct == D("0.5")
