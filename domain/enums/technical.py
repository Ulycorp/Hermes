"""Vocabulaire de l'analyse technique deterministe (phase 2).

Les valeurs proviennent des documents metier (PLAN sections 27, 28, 30 ;
strategie technique sections 4, 8, 12). Toute modification d'une valeur est
une rupture de contrat.
"""

from enum import StrEnum


class DowRegime(StrEnum):
    """Sortie du Dow Engine (PLAN section 27)."""

    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    RANGE = "RANGE"
    TRANSITION = "TRANSITION"
    UNKNOWN = "UNKNOWN"


class SwingKind(StrEnum):
    """Nature d'un point de retournement (PLAN section 26)."""

    HIGH = "HIGH"
    LOW = "LOW"


class CandlePatternType(StrEnum):
    """Figures de chandeliers retenues (PLAN section 28, strategie section 12).

    Morning star et evening star sont implementees mais desactivees par
    defaut : le document metier ne les retient que si leur valeur est
    confirmee par les tests.
    """

    BULLISH_ENGULFING = "BULLISH_ENGULFING"
    BEARISH_ENGULFING = "BEARISH_ENGULFING"
    PIN_BAR = "PIN_BAR"
    HAMMER = "HAMMER"
    SHOOTING_STAR = "SHOOTING_STAR"
    MORNING_STAR = "MORNING_STAR"
    EVENING_STAR = "EVENING_STAR"


class PatternDirection(StrEnum):
    """Sens d'une figure de chandelier."""

    BULLISH = "BULLISH"
    BEARISH = "BEARISH"


class VolatilityState(StrEnum):
    """Etat de volatilite par percentile d'ATR (PLAN section 30)."""

    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    EXTREME = "EXTREME"


class EmaAlignment(StrEnum):
    """Alignement prix/EMA20/EMA50/EMA200 (strategie technique section 8).

    BULLISH_STACK = prix > EMA20 > EMA50 > EMA200 (inegalites strictes).
    """

    BULLISH_STACK = "BULLISH_STACK"
    BEARISH_STACK = "BEARISH_STACK"
    MIXED = "MIXED"


class MomentumDirection(StrEnum):
    """Direction courte du momentum (comparaison des deux derniers RSI)."""

    RISING = "RISING"
    FALLING = "FALLING"
    FLAT = "FLAT"


class ConfirmationStatus(StrEnum):
    """Verdict du Confirmation Engine (PLAN section 29, strategie section 13).

    UNCONFIRMED = la bougie suivante n'a pas confirme sans detruire le
    pattern : le setup reste en WAIT. REJECTED = le pattern est detruit.
    """

    CONFIRMED = "CONFIRMED"
    UNCONFIRMED = "UNCONFIRMED"
    REJECTED = "REJECTED"
