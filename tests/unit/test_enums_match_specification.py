"""Garde-fou : le vocabulaire enumere doit rester conforme aux documents.

Ces listes sont recopiees litteralement des documents metier. Elles servent de
test de non-regression : si quelqu'un renomme un etat dans le code sans
modifier le document correspondant, la CI echoue.
"""

from domain.enums import (
    STRUCTURAL_TIMEFRAMES,
    CandlePatternType,
    DecisionType,
    DiscrepancyKind,
    DowRegime,
    EventType,
    LessonStatus,
    LevelOrigin,
    OrderStatus,
    PositionState,
    RiskLockState,
    SetupState,
    Timeframe,
    TradingMode,
    VolatilityState,
    WatchConditionType,
    ZoneStatus,
)


def test_decision_types() -> None:
    """MASTER section 1.1."""
    assert {member.value for member in DecisionType} == {
        "TRADE",
        "WAIT",
        "NO_TRADE",
        "HOLD",
        "MODIFY",
        "CLOSE",
        "CANCEL",
    }


def test_setup_states() -> None:
    """MASTER section 31."""
    assert [member.value for member in SetupState] == [
        "DISCOVERED",
        "FUNDAMENTAL_VALIDATED",
        "TECHNICAL_WAIT",
        "READY_FOR_REVIEW",
        "APPROVED_BY_HERMES",
        "RISK_REJECTED",
        "RISK_APPROVED",
        "ORDER_PENDING",
        "POSITION_OPEN",
        "CANCELLED",
        "INVALIDATED",
        "EXPIRED",
        "CLOSED",
        "POST_ANALYZED",
    ]


def test_risk_lock_states() -> None:
    """MASTER section 32 et sheet section 38."""
    assert {member.value for member in RiskLockState} == {
        "ACTIVE",
        "WAITING",
        "LOCKED_WIN",
        "LOCKED_TWO_LOSSES",
        "LOCKED_MAX_TRADES",
        "LOCKED_MAX_OPEN_POSITIONS",
        "LOCKED_RISK_BUDGET",
        "LOCKED_PORTFOLIO_RISK",
        "KILL_SWITCH",
    }


def test_position_states() -> None:
    """PLAN section 93."""
    assert [member.value for member in PositionState] == [
        "PENDING",
        "OPEN",
        "MODIFICATION_PENDING",
        "CLOSING",
        "CLOSED",
        "ERROR",
    ]


def test_lesson_states() -> None:
    """MASTER section 18."""
    assert [member.value for member in LessonStatus] == [
        "OBSERVATION",
        "HYPOTHESIS",
        "UNDER_TEST",
        "VALIDATED",
        "REJECTED",
        "DEPRECATED",
    ]


def test_minimum_event_catalogue() -> None:
    """MASTER section 14 : les 19 evenements minimum."""
    assert {member.value for member in EventType} == {
        "PRICE_ZONE_ENTERED",
        "ZONE_BROKEN",
        "RETEST_DETECTED",
        "CANDLE_H1_CLOSED",
        "CANDLE_H4_CLOSED",
        "CANDLE_D1_CLOSED",
        "BOLLINGER_SQUEEZE",
        "VOLATILITY_SPIKE",
        "MACRO_RELEASE",
        "CENTRAL_BANK_EVENT",
        "ORDER_FILLED",
        "STOP_HIT",
        "TP_HIT",
        "POSITION_CLOSED",
        "SPREAD_ABNORMAL",
        "SETUP_EXPIRED",
        "BROKER_DISCONNECTED",
        "DATA_FEED_FAILURE",
        "RISK_LIMIT_REACHED",
    }


def test_watch_condition_types() -> None:
    """PLAN section 90."""
    assert {member.value for member in WatchConditionType} == {
        "PRICE_IN_ZONE",
        "PRICE_BREAKS_LEVEL",
        "CANDLE_CLOSE",
        "MACRO_EVENT",
        "SETUP_EXPIRY",
        "VOLATILITY_THRESHOLD",
        "SPREAD_THRESHOLD",
    }


def test_dow_regimes() -> None:
    """PLAN section 27."""
    assert {member.value for member in DowRegime} == {
        "BULLISH",
        "BEARISH",
        "RANGE",
        "TRANSITION",
        "UNKNOWN",
    }


def test_volatility_states() -> None:
    """PLAN section 30."""
    assert [member.value for member in VolatilityState] == [
        "LOW",
        "NORMAL",
        "HIGH",
        "EXTREME",
    ]


def test_candlestick_patterns_minimum_catalogue() -> None:
    """PLAN section 28 : 5 figures obligatoires + 2 optionnelles."""
    assert {member.value for member in CandlePatternType} == {
        "BULLISH_ENGULFING",
        "BEARISH_ENGULFING",
        "PIN_BAR",
        "HAMMER",
        "SHOOTING_STAR",
        "MORNING_STAR",
        "EVENING_STAR",
    }


def test_structural_timeframes() -> None:
    """Strategie technique section 3 : Weekly -> Daily -> H4 -> H1."""
    assert STRUCTURAL_TIMEFRAMES == (
        Timeframe.W1,
        Timeframe.D1,
        Timeframe.H4,
        Timeframe.H1,
    )


def test_zone_statuses() -> None:
    """PLAN section 36."""
    assert [member.value for member in ZoneStatus] == [
        "CANDIDATE",
        "ACTIVE",
        "BROKEN",
        "FLIPPED",
        "EXPIRED",
    ]


def test_level_origins_cover_the_documented_sources() -> None:
    """PLAN section 37 : swings, consolidations, breakout origins, reactions."""
    assert {member.value for member in LevelOrigin} == {
        "SWING_HIGH",
        "SWING_LOW",
        "CONSOLIDATION_HIGH",
        "CONSOLIDATION_LOW",
        "BREAKOUT_ORIGIN",
        "REACTION_HIGH",
        "REACTION_LOW",
    }


def test_order_statuses() -> None:
    """PLAN section 61 + etat de securite `UNKNOWN` (PLAN sections 64-65)."""
    assert {member.value for member in OrderStatus} == {
        "PENDING",
        "SUBMITTED",
        "FILLED",
        "CANCELLED",
        "REJECTED",
        "EXPIRED",
        "UNKNOWN",
    }


def test_reconciliation_discrepancies() -> None:
    """PLAN section 65 : les cinq ecarts a detecter."""
    assert {member.value for member in DiscrepancyKind} == {
        "MISSING_LOCAL",
        "MISSING_BROKER",
        "QUANTITY_MISMATCH",
        "STOP_MISMATCH",
        "TARGET_MISMATCH",
    }


def test_operating_modes_progression() -> None:
    """FONCTIONNEMENT sections 42-43 : OBSERVE en premier, LIVE en dernier."""
    modes = [member.value for member in TradingMode]

    assert modes == [
        "OBSERVE",
        "SHADOW",
        "DEMO_MANUAL_APPROVAL",
        "DEMO_AUTONOMOUS",
        "LIVE",
    ]
    assert TradingMode.OBSERVE.allows_broker_writes is False
    assert TradingMode.SHADOW.allows_broker_writes is False
    assert TradingMode.DEMO_MANUAL_APPROVAL.requires_human_approval is True
