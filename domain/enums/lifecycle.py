"""Machines a etats et vocabulaire de cycle de vie.

Chaque enumeration reprend litteralement une liste d'un document metier ;
la reference est indiquee dans la docstring. Ne pas ajouter de valeur sans
modifier le document correspondant.
"""

from enum import StrEnum


class DecisionType(StrEnum):
    """Decisions metier produites exclusivement par Hermes (MASTER section 1.1)."""

    TRADE = "TRADE"
    WAIT = "WAIT"
    NO_TRADE = "NO_TRADE"
    HOLD = "HOLD"
    MODIFY = "MODIFY"
    CLOSE = "CLOSE"
    CANCEL = "CANCEL"


class SetupState(StrEnum):
    """Etats d'un setup (MASTER section 31). Chaque transition est journalisee."""

    DISCOVERED = "DISCOVERED"
    FUNDAMENTAL_VALIDATED = "FUNDAMENTAL_VALIDATED"
    TECHNICAL_WAIT = "TECHNICAL_WAIT"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    APPROVED_BY_HERMES = "APPROVED_BY_HERMES"
    RISK_REJECTED = "RISK_REJECTED"
    RISK_APPROVED = "RISK_APPROVED"
    ORDER_PENDING = "ORDER_PENDING"
    POSITION_OPEN = "POSITION_OPEN"
    CANCELLED = "CANCELLED"
    INVALIDATED = "INVALIDATED"
    EXPIRED = "EXPIRED"
    CLOSED = "CLOSED"
    POST_ANALYZED = "POST_ANALYZED"


class PositionState(StrEnum):
    """Etats d'une position (PLAN section 93)."""

    PENDING = "PENDING"
    OPEN = "OPEN"
    MODIFICATION_PENDING = "MODIFICATION_PENDING"
    CLOSING = "CLOSING"
    CLOSED = "CLOSED"
    ERROR = "ERROR"


class RiskLockState(StrEnum):
    """Etats journaliers du Risk Engine (MASTER section 32, sheet section 38)."""

    ACTIVE = "ACTIVE"
    WAITING = "WAITING"
    LOCKED_WIN = "LOCKED_WIN"
    LOCKED_TWO_LOSSES = "LOCKED_TWO_LOSSES"
    LOCKED_MAX_TRADES = "LOCKED_MAX_TRADES"
    LOCKED_MAX_OPEN_POSITIONS = "LOCKED_MAX_OPEN_POSITIONS"
    LOCKED_RISK_BUDGET = "LOCKED_RISK_BUDGET"
    LOCKED_PORTFOLIO_RISK = "LOCKED_PORTFOLIO_RISK"
    KILL_SWITCH = "KILL_SWITCH"

    @property
    def blocks_new_trades(self) -> bool:
        return self not in {RiskLockState.ACTIVE, RiskLockState.WAITING}


class TechnicalVerdict(StrEnum):
    """Sortie du Technical Agent (MASTER section 4.2).

    `TRADE_CANDIDATE` n'est pas une decision : c'est une recommandation
    d'analyste. La decision TRADE appartient a Hermes seul (invariant 1).
    """

    TRADE_CANDIDATE = "TRADE_CANDIDATE"
    WAIT = "WAIT"
    INVALID = "INVALID"


class ReviewSeverity(StrEnum):
    """Classement des remarques du Review Agent (MASTER section 4.4)."""

    BLOCKING = "BLOCKING"
    WARNING = "WARNING"
    INFO = "INFO"


class LessonStatus(StrEnum):
    """Cycle de vie d'une lecon (MASTER section 18).

    Un seul trade ne doit jamais modifier une strategie.
    """

    OBSERVATION = "OBSERVATION"
    HYPOTHESIS = "HYPOTHESIS"
    UNDER_TEST = "UNDER_TEST"
    VALIDATED = "VALIDATED"
    REJECTED = "REJECTED"
    DEPRECATED = "DEPRECATED"


class EventType(StrEnum):
    """Catalogue ferme des evenements de l'Event Bus.

    Trois familles, trois documents :

    - le socle historique (MASTER section 14) : marche, ordres, anomalies ;
    - les jalons **temporels** de la routine quotidienne (plan section 13.1) ;
    - les evenements **de niveau** intraday (plan section 13.2).

    Le catalogue est ferme au sens propre : `ROUTING` est exhaustif sur cette
    enumeration et un type ajoute sans politique casse la CI. Inventer un
    evenement « utile » ici, c'est ajouter un declencheur que la strategie
    n'a pas demande.
    """

    # --- Socle MASTER section 14 -----------------------------------------
    PRICE_ZONE_ENTERED = "PRICE_ZONE_ENTERED"
    ZONE_BROKEN = "ZONE_BROKEN"
    RETEST_DETECTED = "RETEST_DETECTED"
    CANDLE_H1_CLOSED = "CANDLE_H1_CLOSED"
    CANDLE_H4_CLOSED = "CANDLE_H4_CLOSED"
    CANDLE_D1_CLOSED = "CANDLE_D1_CLOSED"
    BOLLINGER_SQUEEZE = "BOLLINGER_SQUEEZE"
    VOLATILITY_SPIKE = "VOLATILITY_SPIKE"
    MACRO_RELEASE = "MACRO_RELEASE"
    CENTRAL_BANK_EVENT = "CENTRAL_BANK_EVENT"
    ORDER_FILLED = "ORDER_FILLED"
    STOP_HIT = "STOP_HIT"
    TP_HIT = "TP_HIT"
    POSITION_CLOSED = "POSITION_CLOSED"
    SPREAD_ABNORMAL = "SPREAD_ABNORMAL"
    SETUP_EXPIRED = "SETUP_EXPIRED"
    BROKER_DISCONNECTED = "BROKER_DISCONNECTED"
    DATA_FEED_FAILURE = "DATA_FEED_FAILURE"
    RISK_LIMIT_REACHED = "RISK_LIMIT_REACHED"

    # --- Jalons temporels de la routine (plan section 13.1) ---------------
    TRADING_DAY_RESET = "TRADING_DAY_RESET"
    ASIA_SENTINEL_STARTED = "ASIA_SENTINEL_STARTED"
    ASIA_EVENT_DETECTED = "ASIA_EVENT_DETECTED"
    ASIA_RANGE_FINALIZED = "ASIA_RANGE_FINALIZED"
    MORNING_BRIEF_DUE = "MORNING_BRIEF_DUE"
    MORNING_BRIEF_COMPLETED = "MORNING_BRIEF_COMPLETED"
    WATCHLIST_LOCKED = "WATCHLIST_LOCKED"
    LONDON_PREOPEN_STARTED = "LONDON_PREOPEN_STARTED"
    LONDON_PRIME_STARTED = "LONDON_PRIME_STARTED"
    MIDDAY_STARTED = "MIDDAY_STARTED"
    US_BLACKOUT_STARTED = "US_BLACKOUT_STARTED"
    MACRO_RELEASED = "MACRO_RELEASED"
    POST_NEWS_OBSERVATION_COMPLETED = "POST_NEWS_OBSERVATION_COMPLETED"
    OVERLAP_STARTED = "OVERLAP_STARTED"
    ENTRY_LOCK_REACHED = "ENTRY_LOCK_REACHED"
    TIME_STOP_REVIEW_DUE = "TIME_STOP_REVIEW_DUE"
    MANDATORY_FLAT_DUE = "MANDATORY_FLAT_DUE"
    DAILY_JOURNAL_DUE = "DAILY_JOURNAL_DUE"
    WEEKLY_REVIEW_DUE = "WEEKLY_REVIEW_DUE"

    # --- Evenements de niveau intraday (plan section 13.2) ----------------
    PDH_TOUCHED = "PDH_TOUCHED"
    PDL_TOUCHED = "PDL_TOUCHED"
    ASIA_HIGH_SWEPT = "ASIA_HIGH_SWEPT"
    ASIA_LOW_SWEPT = "ASIA_LOW_SWEPT"
    ASIA_RANGE_BROKEN = "ASIA_RANGE_BROKEN"
    ASIA_RANGE_RECLAIMED = "ASIA_RANGE_RECLAIMED"
    SESSION_VWAP_TOUCHED = "SESSION_VWAP_TOUCHED"
    POST_NEWS_LEVEL_RETESTED = "POST_NEWS_LEVEL_RETESTED"
    SESSION_HIGH_BROKEN = "SESSION_HIGH_BROKEN"
    SESSION_LOW_BROKEN = "SESSION_LOW_BROKEN"


class EventSeverity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class EventStatus(StrEnum):
    """Etat de traitement d'un evenement dans l'outbox (PLAN section 88)."""

    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"
    DEAD_LETTER = "DEAD_LETTER"


class EventPolicy(StrEnum):
    """Politique de routage appliquee a un evenement (MASTER section 14)."""

    IGNORE = "IGNORE"
    UPDATE_STATE = "UPDATE_STATE"
    DETERMINISTIC_CHECK = "DETERMINISTIC_CHECK"
    WAKE_HERMES = "WAKE_HERMES"
    KILL_SWITCH = "KILL_SWITCH"


class WatchConditionType(StrEnum):
    """Types de conditions de surveillance (PLAN section 90, plan section 13.2).

    Les sept premiers types viennent du socle ; les sept suivants portent les
    niveaux intraday. Chaque type a exactement un evaluateur, et un type sans
    evaluateur fait echouer le Watcher au demarrage plutot qu'en silence.
    """

    PRICE_IN_ZONE = "PRICE_IN_ZONE"
    PRICE_BREAKS_LEVEL = "PRICE_BREAKS_LEVEL"
    CANDLE_CLOSE = "CANDLE_CLOSE"
    MACRO_EVENT = "MACRO_EVENT"
    SETUP_EXPIRY = "SETUP_EXPIRY"
    VOLATILITY_THRESHOLD = "VOLATILITY_THRESHOLD"
    SPREAD_THRESHOLD = "SPREAD_THRESHOLD"
    ASIA_RANGE_BREAK = "ASIA_RANGE_BREAK"
    ASIA_RANGE_RECLAIM = "ASIA_RANGE_RECLAIM"
    LIQUIDITY_SWEEP = "LIQUIDITY_SWEEP"
    INTRADAY_LEVEL_TOUCH = "INTRADAY_LEVEL_TOUCH"
    SESSION_VWAP_TOUCH = "SESSION_VWAP_TOUCH"
    POST_NEWS_RETEST = "POST_NEWS_RETEST"
    SESSION_EXTREME_BREAK = "SESSION_EXTREME_BREAK"


class TradeOutcome(StrEnum):
    WIN = "WIN"
    LOSS = "LOSS"
    FLAT = "FLAT"


class AnalysisQuality(StrEnum):
    """Qualite d'une analyse post-trade (MASTER section 4.5)."""

    CORRECT = "CORRECT"
    PARTIAL = "PARTIAL"
    WRONG = "WRONG"


class EntryTimingQuality(StrEnum):
    GOOD = "GOOD"
    EARLY = "EARLY"
    LATE = "LATE"
    BAD = "BAD"


class StopQuality(StrEnum):
    GOOD = "GOOD"
    TOO_TIGHT = "TOO_TIGHT"
    TOO_WIDE = "TOO_WIDE"


class TargetQuality(StrEnum):
    GOOD = "GOOD"
    TOO_AMBITIOUS = "TOO_AMBITIOUS"
    TOO_CONSERVATIVE = "TOO_CONSERVATIVE"


class SizingQuality(StrEnum):
    GOOD = "GOOD"
    TOO_HIGH = "TOO_HIGH"
    TOO_LOW = "TOO_LOW"


class ExecutionQuality(StrEnum):
    GOOD = "GOOD"
    SLIPPAGE = "SLIPPAGE"
    ERROR = "ERROR"
