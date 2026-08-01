"""Enumerations transverses.

Les valeurs sont celles ecrites dans les documents metier : elles servent de
vocabulaire commun aux logs, aux contrats JSON, aux tests et au dashboard.
Toute modification d'une valeur est une rupture de contrat.
"""

from datetime import timedelta
from enum import StrEnum


class Environment(StrEnum):
    """Environnement applicatif (PLAN section 14)."""

    DEV = "dev"
    TEST = "test"
    DEMO = "demo"
    LIVE = "live"


class BrokerEnvironment(StrEnum):
    """Environnement broker. Phase 1 : verrouille sur DEMO (MASTER section 1.5)."""

    DEMO = "DEMO"
    LIVE = "LIVE"


class TradingMode(StrEnum):
    """Modes operationnels (FONCTIONNEMENT section 42).

    Progression imposee : OBSERVE -> SHADOW -> DEMO_MANUAL_APPROVAL ->
    DEMO_AUTONOMOUS. LIVE n'est pas active initialement.
    """

    OBSERVE = "OBSERVE"
    SHADOW = "SHADOW"
    DEMO_MANUAL_APPROVAL = "DEMO_MANUAL_APPROVAL"
    DEMO_AUTONOMOUS = "DEMO_AUTONOMOUS"
    LIVE = "LIVE"

    @property
    def allows_broker_writes(self) -> bool:
        """True si le mode autorise une ecriture broker via l'Execution Gateway.

        OBSERVE n'emet aucun ordre, SHADOW produit des trades hypothetiques.
        """
        return self in {
            TradingMode.DEMO_MANUAL_APPROVAL,
            TradingMode.DEMO_AUTONOMOUS,
            TradingMode.LIVE,
        }

    @property
    def requires_human_approval(self) -> bool:
        return self is TradingMode.DEMO_MANUAL_APPROVAL


class TradingStatus(StrEnum):
    """Resultat du controle de securite au demarrage (PLAN section 150)."""

    ENABLED = "TRADING_ENABLED"
    DISABLED = "TRADING_DISABLED"


class StrategyArea(StrEnum):
    """Domaine metier d'une regle ou d'une version de strategie."""

    FUNDAMENTAL = "FUNDAMENTAL"
    TECHNICAL = "TECHNICAL"
    RISK = "RISK"


class StrategyVersionStatus(StrEnum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    DEPRECATED = "DEPRECATED"


class Direction(StrEnum):
    LONG = "LONG"
    SHORT = "SHORT"

    @property
    def opposite(self) -> "Direction":
        return Direction.SHORT if self is Direction.LONG else Direction.LONG


class Timeframe(StrEnum):
    """Unites de temps. La strategie technique travaille sur W1/D1/H4/H1."""

    M1 = "M1"
    M5 = "M5"
    M15 = "M15"
    M30 = "M30"
    H1 = "H1"
    H4 = "H4"
    D1 = "D1"
    W1 = "W1"

    @property
    def duration(self) -> timedelta:
        return _TIMEFRAME_DURATIONS[self]


_TIMEFRAME_DURATIONS: dict[Timeframe, timedelta] = {
    Timeframe.M1: timedelta(minutes=1),
    Timeframe.M5: timedelta(minutes=5),
    Timeframe.M15: timedelta(minutes=15),
    Timeframe.M30: timedelta(minutes=30),
    Timeframe.H1: timedelta(hours=1),
    Timeframe.H4: timedelta(hours=4),
    Timeframe.D1: timedelta(days=1),
    Timeframe.W1: timedelta(days=7),
}

#: Timeframes structurels imposes par la strategie technique (section 3).
STRUCTURAL_TIMEFRAMES: tuple[Timeframe, ...] = (
    Timeframe.W1,
    Timeframe.D1,
    Timeframe.H4,
    Timeframe.H1,
)


class HealthState(StrEnum):
    UP = "UP"
    DEGRADED = "DEGRADED"
    DOWN = "DOWN"
