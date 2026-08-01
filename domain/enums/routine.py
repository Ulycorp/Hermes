"""Vocabulaire de la routine quotidienne day trading.

Source : `docs/strategie/routine_quotidienne_daytrading.md` et
`docs/implementation/HERMES_FOREX_PLAN_ENRICHISSEMENT_DAYTRADING.md`.

Les valeurs sont copiees litteralement des documents : elles servent de
vocabulaire commun aux journaux, aux contrats JSON, aux tests et au
dashboard. Toute modification d'une valeur est une rupture de contrat.

Deux enumerations se ressemblent et ne doivent pas etre confondues :

- `TradingPhase` est une **lecture de l'horloge** : a un instant donne, le
  calendrier repond dans quelle phase de la journee on se trouve. Elle est
  calculee, jamais stockee comme un etat.
- `RoutineState` est l'**etat de la machine** : ou en est reellement la
  journee. Elle avance par transitions, peut echouer, et se persiste.

Une journee peut etre en phase `LONDON_PRIME` alors que la machine est encore
en `BRIEF_BUILDING` — c'est precisement l'anomalie que la separation rend
visible.
"""

from enum import StrEnum


class TradingPhase(StrEnum):
    """Phase de la journee, deduite de l'heure de Paris (plan section 3.5)."""

    RESET = "RESET"
    ASIA_SENTINEL = "ASIA_SENTINEL"
    MORNING_BRIEF = "MORNING_BRIEF"
    LONDON_PREOPEN = "LONDON_PREOPEN"
    LONDON_PRIME = "LONDON_PRIME"
    MIDDAY = "MIDDAY"
    US_NEWS_BLACKOUT = "US_NEWS_BLACKOUT"
    LONDON_NY_OVERLAP = "LONDON_NY_OVERLAP"
    NY_AFTERNOON = "NY_AFTERNOON"
    FOMC_OBSERVATION = "FOMC_OBSERVATION"
    ENTRY_CLOSED = "ENTRY_CLOSED"
    PRE_FLAT = "PRE_FLAT"
    MANDATORY_FLAT = "MANDATORY_FLAT"
    JOURNAL = "JOURNAL"
    WEEKLY_REVIEW = "WEEKLY_REVIEW"
    CLOSED = "CLOSED"

    @property
    def allows_new_entries(self) -> bool:
        """Phases ou une nouvelle entree est envisageable.

        « Envisageable » n'est pas « autorisee » : la fenetre de la paire, le
        blackout, la watchlist et le Risk Engine decident ensuite. Cette
        propriete ne fait qu'ecarter les phases ou la question ne se pose
        meme pas — pre-open (« le premier mouvement de 08h est souvent un
        piege »), blackout US, observation FOMC, et tout ce qui suit
        l'entry lock.
        """
        return self in _ENTRY_PHASES

    @property
    def is_prime(self) -> bool:
        """Les deux fenetres prime : « 3-4 heures de marche, pas 16 »."""
        return self in {TradingPhase.LONDON_PRIME, TradingPhase.LONDON_NY_OVERLAP}


#: Phases ouvertes aux nouvelles entrees. `MIDDAY` et `NY_AFTERNOON` y
#: figurent parce que les documents y autorisent une exception (setup A+ /
#: journee exceptionnelle) ; la restriction est appliquee plus loin, pas ici.
_ENTRY_PHASES: frozenset[TradingPhase] = frozenset(
    {
        TradingPhase.ASIA_SENTINEL,
        TradingPhase.LONDON_PRIME,
        TradingPhase.MIDDAY,
        TradingPhase.LONDON_NY_OVERLAP,
        TradingPhase.NY_AFTERNOON,
    }
)


class RoutineState(StrEnum):
    """Etat de la machine de journee (plan section 12.2)."""

    CREATED = "CREATED"
    RESET_CHECKS = "RESET_CHECKS"
    ASIA_SENTINEL = "ASIA_SENTINEL"
    BRIEF_BUILDING = "BRIEF_BUILDING"
    BRIEF_VALIDATED = "BRIEF_VALIDATED"
    WATCHLIST_LOCKED = "WATCHLIST_LOCKED"
    LONDON_PREOPEN = "LONDON_PREOPEN"
    LONDON_PRIME = "LONDON_PRIME"
    MIDDAY = "MIDDAY"
    US_BLACKOUT = "US_BLACKOUT"
    OVERLAP = "OVERLAP"
    NY_AFTERNOON = "NY_AFTERNOON"
    FOMC_OBSERVATION = "FOMC_OBSERVATION"
    ENTRY_CLOSED = "ENTRY_CLOSED"
    FLATTENING = "FLATTENING"
    JOURNALING = "JOURNALING"
    WEEKLY_REVIEW = "WEEKLY_REVIEW"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"

    @property
    def is_terminal(self) -> bool:
        return self in {RoutineState.COMPLETED, RoutineState.FAILED}


class TradingDayStatus(StrEnum):
    """Etat d'une journee de trading (plan section 4.3)."""

    OPEN = "OPEN"
    #: Une anomalie au reset de 23h00 : la journee existe mais ne tradera pas
    #: (routine section « 23h00 » : « si une anomalie : NO_TRADE demain »).
    NO_TRADE_DEFAULT = "NO_TRADE_DEFAULT"
    CLOSED = "CLOSED"
    FAILED = "FAILED"

    @property
    def allows_new_entries(self) -> bool:
        return self is TradingDayStatus.OPEN


class TradingSession(StrEnum):
    """Sessions de marche, base des statistiques segmentees (section 17.4)."""

    ASIA = "ASIA"
    LONDON = "LONDON"
    OVERLAP = "OVERLAP"
    NEW_YORK = "NEW_YORK"
    OFF_SESSION = "OFF_SESSION"


class CurrencyGroup(StrEnum):
    """Groupes de devises des fenetres horaires (section 3.7).

    Le groupe determine quand une devise est tradable. Une paire herite des
    fenetres de **ses deux** devises, intersectees.
    """

    EUROPE = "EUROPE"
    AMERICAS = "AMERICAS"
    ASIA_PACIFIC = "ASIA_PACIFIC"


class LiquidityTier(StrEnum):
    """Hierarchie de liquidite (section 6.12), hard gate.

    Le tier 3 est exclu en version 1 : « spreads et gaps incompatibles avec
    un risk engine serieux ».
    """

    TIER_1 = "TIER_1"
    TIER_2 = "TIER_2"
    TIER_3 = "TIER_3"

    @property
    def is_tradable(self) -> bool:
        return self is not LiquidityTier.TIER_3


class DriverType(StrEnum):
    """Nature du driver du jour (section 4.5).

    Question centrale : « quelle histoire le marche est-il en train de trader
    aujourd'hui ? »
    """

    INFLATION = "INFLATION"
    EMPLOYMENT = "EMPLOYMENT"
    CENTRAL_BANK = "CENTRAL_BANK"
    RATES = "RATES"
    RISK_ON = "RISK_ON"
    RISK_OFF = "RISK_OFF"
    COMMODITY = "COMMODITY"
    CHINA = "CHINA"
    TECHNICAL_LIQUIDITY = "TECHNICAL_LIQUIDITY"
    MIXED = "MIXED"
    NONE = "NONE"


class VetoStrength(StrEnum):
    """Force du veto du biais de fond (section 6.3).

    Le biais ne declenche jamais un trade ; il peut seulement freiner.
    """

    NONE = "NONE"
    SOFT = "SOFT"
    HARD = "HARD"


class TriangulationVerdict(StrEnum):
    """Coherence d'une croix avec ses deux jambes (section 6.11).

    « Une croix n'est jamais un marche independant : c'est un produit de deux
    jambes. »
    """

    COHERENT = "COHERENT"
    MIXED = "MIXED"
    INCOHERENT = "INCOHERENT"
    UNKNOWN = "UNKNOWN"


class SafeHavenContext(StrEnum):
    """Regime de risque global (section 6.8)."""

    RISK_ON = "RISK_ON"
    RISK_OFF = "RISK_OFF"
    NEUTRAL = "NEUTRAL"
    UNKNOWN = "UNKNOWN"


class IntradayLevelType(StrEnum):
    """Types de niveaux de la carte intraday (section 4.8)."""

    PDH = "PDH"
    PDL = "PDL"
    ASIA_HIGH = "ASIA_HIGH"
    ASIA_LOW = "ASIA_LOW"
    SESSION_HIGH = "SESSION_HIGH"
    SESSION_LOW = "SESSION_LOW"
    H4_OVERNIGHT_SUPPORT = "H4_OVERNIGHT_SUPPORT"
    H4_OVERNIGHT_RESISTANCE = "H4_OVERNIGHT_RESISTANCE"
    SESSION_VWAP = "SESSION_VWAP"
    POST_NEWS_HIGH = "POST_NEWS_HIGH"
    POST_NEWS_LOW = "POST_NEWS_LOW"
    POST_NEWS_RETEST = "POST_NEWS_RETEST"
    LIQUIDITY_POOL = "LIQUIDITY_POOL"


class OvernightZoneStatus(StrEnum):
    """Sort d'une zone H4 pendant la nuit (section 9.5)."""

    ACTIVE = "ACTIVE"
    TOUCHED = "TOUCHED"
    BROKEN = "BROKEN"
    REJECTED = "REJECTED"


class IntradaySetupType(StrEnum):
    """Setups intraday ajoutes aux setups existants (sections 9.7 a 9.10)."""

    ASIA_RANGE_BREAKOUT_RETEST = "ASIA_RANGE_BREAKOUT_RETEST"
    SWEEP_RECLAIM = "SWEEP_RECLAIM"
    INTRADAY_LEVEL_PULLBACK = "INTRADAY_LEVEL_PULLBACK"
    ASIA_CONTINUATION = "ASIA_CONTINUATION"


class PostNewsState(StrEnum):
    """Machine d'etat post-news (section 10.4).

    « Hermes ne trade jamais le spike » : aucun etat ne permet d'executer
    entre `EVENT_RELEASED` et `WAIT_TECHNICAL_RETEST`.
    """

    PRE_EVENT_BLACKOUT = "PRE_EVENT_BLACKOUT"
    EVENT_RELEASED = "EVENT_RELEASED"
    SPIKE_OBSERVATION = "SPIKE_OBSERVATION"
    REACTION_ANALYSIS = "REACTION_ANALYSIS"
    PLAN_UPDATED = "PLAN_UPDATED"
    WAIT_TECHNICAL_RETEST = "WAIT_TECHNICAL_RETEST"
    READY = "READY"
    EXPIRED = "EXPIRED"


class EventTier(StrEnum):
    """Importance d'une publication macro (section 5.3)."""

    TIER_1 = "TIER_1"
    TIER_2 = "TIER_2"
    TIER_3 = "TIER_3"


class DataQualityStatus(StrEnum):
    """Fraicheur et fiabilite d'une donnee (section 5.6).

    Une donnee critique absente ne devient jamais une valeur plausible : elle
    remonte a Hermes en `ANALYSIS_DEGRADED`.
    """

    FRESH = "FRESH"
    STALE = "STALE"
    MISSING = "MISSING"
    INCONSISTENT = "INCONSISTENT"

    @property
    def is_usable(self) -> bool:
        return self is DataQualityStatus.FRESH


class RegulatorState(StrEnum):
    """Regulateur statistique de risque (sections 11.6 et 17.3).

    « Ca transforme le kill switch binaire en regulateur progressif. »
    """

    NORMAL = "NORMAL"
    REDUCED = "REDUCED"
    STOPPED_REVIEW = "STOPPED_REVIEW"


class WeeklyDecision(StrEnum):
    """Decisions de la revue hebdomadaire (section 17.6)."""

    KEEP_ACTIVE = "KEEP_ACTIVE"
    REDUCE_RISK = "REDUCE_RISK"
    DISABLE_SESSION = "DISABLE_SESSION"
    DISABLE_PAIR = "DISABLE_PAIR"
    DISABLE_SETUP = "DISABLE_SETUP"
    REQUIRE_REVIEW = "REQUIRE_REVIEW"


class NoTradeReason(StrEnum):
    """Codes de refus journalises (section 16.2).

    « Un bon refus doit etre journalise » : sans ces codes, le systeme ne
    saurait pas distinguer une journee sans opportunite d'une journee ou il
    s'est bloque lui-meme.
    """

    BLACKOUT = "BLACKOUT"
    NO_EDGE = "NO_EDGE"
    RANGE_REGIME = "RANGE_REGIME"
    LIQUIDITY_TIER = "LIQUIDITY_TIER"
    WINDOW_CLOSED = "WINDOW_CLOSED"
    BACKGROUND_VETO = "BACKGROUND_VETO"
    RR_TOO_LOW = "RR_TOO_LOW"
    STOP_TOO_LARGE = "STOP_TOO_LARGE"
    CROSS_INCOHERENT = "CROSS_INCOHERENT"
    RISK_LOCK = "RISK_LOCK"
    NO_CONFIRMATION = "NO_CONFIRMATION"
    TIME_TO_FLAT_INSUFFICIENT = "TIME_TO_FLAT_INSUFFICIENT"
    NOT_IN_WATCHLIST = "NOT_IN_WATCHLIST"


class FlatOutcome(StrEnum):
    """Issue d'une operation de flat (section 14.3)."""

    NOTHING_TO_CLOSE = "NOTHING_TO_CLOSE"
    CLOSED = "CLOSED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"

    @property
    def is_clean(self) -> bool:
        return self in {FlatOutcome.NOTHING_TO_CLOSE, FlatOutcome.CLOSED}


class TimeStopVerdict(StrEnum):
    """Reponse a la question du time stop (section 14.2).

    > Le trade a-t-il encore une raison d'exister dans sa fenetre ?
    """

    KEEP = "KEEP"
    CLOSE = "CLOSE"
    FORCED_BY_FLAT = "FORCED_BY_FLAT"


class WatchlistEntryStatus(StrEnum):
    """Cycle de vie d'une entree de watchlist (section 4.6)."""

    PLANNED = "PLANNED"
    ARMED = "ARMED"
    TRIGGERED = "TRIGGERED"
    INVALIDATED = "INVALIDATED"
    EXPIRED = "EXPIRED"


__all__ = [
    "CurrencyGroup",
    "DataQualityStatus",
    "DriverType",
    "EventTier",
    "FlatOutcome",
    "IntradayLevelType",
    "IntradaySetupType",
    "LiquidityTier",
    "NoTradeReason",
    "OvernightZoneStatus",
    "PostNewsState",
    "RegulatorState",
    "RoutineState",
    "SafeHavenContext",
    "TimeStopVerdict",
    "TradingDayStatus",
    "TradingPhase",
    "TradingSession",
    "TriangulationVerdict",
    "VetoStrength",
    "WatchlistEntryStatus",
    "WeeklyDecision",
]
