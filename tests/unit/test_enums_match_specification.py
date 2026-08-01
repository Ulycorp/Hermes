"""Garde-fou : le vocabulaire enumere doit rester conforme aux documents.

Ces listes sont recopiees litteralement des documents metier. Elles servent de
test de non-regression : si quelqu'un renomme un etat dans le code sans
modifier le document correspondant, la CI echoue.
"""

from domain.enums import (
    STRUCTURAL_TIMEFRAMES,
    CandlePatternType,
    DataQualityStatus,
    DecisionType,
    DiscrepancyKind,
    DowRegime,
    DriverType,
    EventType,
    IntradayLevelType,
    IntradaySetupType,
    LessonStatus,
    LevelOrigin,
    LiquidityTier,
    NoTradeReason,
    OrderStatus,
    PositionState,
    PostNewsState,
    RegulatorState,
    RiskLockState,
    RoutineState,
    SetupState,
    Timeframe,
    TradingMode,
    TradingPhase,
    TriangulationVerdict,
    VetoStrength,
    VolatilityState,
    WatchConditionType,
    WeeklyDecision,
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


#: Le catalogue minimum de MASTER section 14. Il est ferme au sens ou aucun
#: de ces evenements ne peut disparaitre, pas au sens ou rien ne s'y ajoute :
#: l'enrichissement day trading en ajoute 29 (plan sections 13.1 et 13.2).
MASTER_EVENT_CATALOGUE = {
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

#: Ajouts de l'enrichissement : 19 jalons temporels (section 13.1) et
#: 10 evenements de niveau intraday (section 13.2).
DAYTRADING_EVENTS = {
    "TRADING_DAY_RESET",
    "ASIA_SENTINEL_STARTED",
    "ASIA_EVENT_DETECTED",
    "ASIA_RANGE_FINALIZED",
    "MORNING_BRIEF_DUE",
    "MORNING_BRIEF_COMPLETED",
    "WATCHLIST_LOCKED",
    "LONDON_PREOPEN_STARTED",
    "LONDON_PRIME_STARTED",
    "MIDDAY_STARTED",
    "US_BLACKOUT_STARTED",
    "MACRO_RELEASED",
    "POST_NEWS_OBSERVATION_COMPLETED",
    "OVERLAP_STARTED",
    "ENTRY_LOCK_REACHED",
    "TIME_STOP_REVIEW_DUE",
    "MANDATORY_FLAT_DUE",
    "DAILY_JOURNAL_DUE",
    "WEEKLY_REVIEW_DUE",
    "PDH_TOUCHED",
    "PDL_TOUCHED",
    "ASIA_HIGH_SWEPT",
    "ASIA_LOW_SWEPT",
    "ASIA_RANGE_BROKEN",
    "ASIA_RANGE_RECLAIMED",
    "SESSION_VWAP_TOUCHED",
    "POST_NEWS_LEVEL_RETESTED",
    "SESSION_HIGH_BROKEN",
    "SESSION_LOW_BROKEN",
}


def test_the_master_catalogue_survives_the_enrichment() -> None:
    """MASTER section 14 : aucun des 19 evenements d'origine ne disparait."""
    assert {member.value for member in EventType} >= MASTER_EVENT_CATALOGUE


def test_event_catalogue_is_exactly_the_two_documents() -> None:
    """Un evenement hors des deux catalogues est une invention.

    Le Watcher n'a pas le droit d'emettre un fait que personne n'a specifie :
    c'est ce qui a justifie de refuser « stop approche » en phase 10.
    """
    assert {member.value for member in EventType} == MASTER_EVENT_CATALOGUE | DAYTRADING_EVENTS


def test_watch_condition_types() -> None:
    """PLAN section 90, plus les conditions intraday (plan section 13.2)."""
    assert {member.value for member in WatchConditionType} == {
        # PLAN section 90
        "PRICE_IN_ZONE",
        "PRICE_BREAKS_LEVEL",
        "CANDLE_CLOSE",
        "MACRO_EVENT",
        "SETUP_EXPIRY",
        "VOLATILITY_THRESHOLD",
        "SPREAD_THRESHOLD",
        # Enrichissement day trading
        "ASIA_RANGE_BREAK",
        "ASIA_RANGE_RECLAIM",
        "LIQUIDITY_SWEEP",
        "INTRADAY_LEVEL_TOUCH",
        "SESSION_VWAP_TOUCH",
        "SESSION_EXTREME_BREAK",
        "POST_NEWS_RETEST",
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


# ---------------------------------------------------------------------------
# Enrichissement day trading
# ---------------------------------------------------------------------------
#
# Meme discipline que ci-dessus : ces listes sont recopiees des documents
# `routine_quotidienne_daytrading.md`, `ameliorations_daytrading.md` et
# `HERMES_FOREX_PLAN_ENRICHISSEMENT_DAYTRADING.md`. Renommer une phase ou un
# etat dans le code sans toucher au document fait echouer la CI.


def test_trading_phases() -> None:
    """Plan section 3.5, dans l'ordre de la journee."""
    assert [member.value for member in TradingPhase] == [
        "RESET",
        "ASIA_SENTINEL",
        "MORNING_BRIEF",
        "LONDON_PREOPEN",
        "LONDON_PRIME",
        "MIDDAY",
        "US_NEWS_BLACKOUT",
        "LONDON_NY_OVERLAP",
        "NY_AFTERNOON",
        "FOMC_OBSERVATION",
        "ENTRY_CLOSED",
        "PRE_FLAT",
        "MANDATORY_FLAT",
        "JOURNAL",
        "WEEKLY_REVIEW",
        "CLOSED",
    ]


def test_routine_states() -> None:
    """Plan section 12.2, dans l'ordre de progression de la journee."""
    assert [member.value for member in RoutineState] == [
        "CREATED",
        "RESET_CHECKS",
        "ASIA_SENTINEL",
        "BRIEF_BUILDING",
        "BRIEF_VALIDATED",
        "WATCHLIST_LOCKED",
        "LONDON_PREOPEN",
        "LONDON_PRIME",
        "MIDDAY",
        "US_BLACKOUT",
        "OVERLAP",
        "NY_AFTERNOON",
        "FOMC_OBSERVATION",
        "ENTRY_CLOSED",
        "FLATTENING",
        "JOURNALING",
        "WEEKLY_REVIEW",
        "COMPLETED",
        "FAILED",
    ]


def test_driver_types() -> None:
    """Plan section 4.5."""
    assert {member.value for member in DriverType} == {
        "INFLATION",
        "EMPLOYMENT",
        "CENTRAL_BANK",
        "RATES",
        "RISK_ON",
        "RISK_OFF",
        "COMMODITY",
        "CHINA",
        "TECHNICAL_LIQUIDITY",
        "MIXED",
        "NONE",
    }


def test_intraday_level_types() -> None:
    """Plan section 4.8."""
    assert {member.value for member in IntradayLevelType} == {
        "PDH",
        "PDL",
        "ASIA_HIGH",
        "ASIA_LOW",
        "SESSION_HIGH",
        "SESSION_LOW",
        "H4_OVERNIGHT_SUPPORT",
        "H4_OVERNIGHT_RESISTANCE",
        "SESSION_VWAP",
        "POST_NEWS_HIGH",
        "POST_NEWS_LOW",
        "POST_NEWS_RETEST",
        "LIQUIDITY_POOL",
    }


def test_post_news_states() -> None:
    """Plan section 10.4, dans l'ordre : aucun raccourci n'existe."""
    assert [member.value for member in PostNewsState] == [
        "PRE_EVENT_BLACKOUT",
        "EVENT_RELEASED",
        "SPIKE_OBSERVATION",
        "REACTION_ANALYSIS",
        "PLAN_UPDATED",
        "WAIT_TECHNICAL_RETEST",
        "READY",
        "EXPIRED",
    ]


def test_no_trade_reasons() -> None:
    """Plan section 16.2 : les treize codes de refus journalises."""
    assert {member.value for member in NoTradeReason} == {
        "BLACKOUT",
        "NO_EDGE",
        "RANGE_REGIME",
        "LIQUIDITY_TIER",
        "WINDOW_CLOSED",
        "BACKGROUND_VETO",
        "RR_TOO_LOW",
        "STOP_TOO_LARGE",
        "CROSS_INCOHERENT",
        "RISK_LOCK",
        "NO_CONFIRMATION",
        "TIME_TO_FLAT_INSUFFICIENT",
        "NOT_IN_WATCHLIST",
    }


def test_regulator_states() -> None:
    """Plan sections 11.6 et 17.3."""
    assert [member.value for member in RegulatorState] == [
        "NORMAL",
        "REDUCED",
        "STOPPED_REVIEW",
    ]


def test_weekly_decisions() -> None:
    """Plan section 17.6."""
    assert {member.value for member in WeeklyDecision} == {
        "KEEP_ACTIVE",
        "REDUCE_RISK",
        "DISABLE_SESSION",
        "DISABLE_PAIR",
        "DISABLE_SETUP",
        "REQUIRE_REVIEW",
    }


def test_liquidity_tiers_exclude_the_third() -> None:
    """Ameliorations section I.5a : les exotiques sont exclues en version 1."""
    assert [member.value for member in LiquidityTier] == ["TIER_1", "TIER_2", "TIER_3"]
    assert LiquidityTier.TIER_1.is_tradable
    assert LiquidityTier.TIER_2.is_tradable
    assert not LiquidityTier.TIER_3.is_tradable


def test_intraday_setup_types() -> None:
    """Plan sections 9.7 a 9.10 : quatre setups ajoutes aux existants."""
    assert {member.value for member in IntradaySetupType} == {
        "ASIA_RANGE_BREAKOUT_RETEST",
        "SWEEP_RECLAIM",
        "INTRADAY_LEVEL_PULLBACK",
        "ASIA_CONTINUATION",
    }


def test_veto_strengths() -> None:
    """Plan section 6.3 : le biais de fond freine, il ne declenche jamais."""
    assert [member.value for member in VetoStrength] == ["NONE", "SOFT", "HARD"]


def test_triangulation_verdicts() -> None:
    """Plan section 6.11."""
    assert {member.value for member in TriangulationVerdict} == {
        "COHERENT",
        "MIXED",
        "INCOHERENT",
        "UNKNOWN",
    }


def test_data_quality_statuses() -> None:
    """Plan section 5.6 : seul FRESH est utilisable."""
    assert {member.value for member in DataQualityStatus} == {
        "FRESH",
        "STALE",
        "MISSING",
        "INCONSISTENT",
    }
    assert DataQualityStatus.FRESH.is_usable
    assert not DataQualityStatus.STALE.is_usable
