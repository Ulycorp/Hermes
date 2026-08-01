"""Vocabulaire de l'execution (PLAN sections 61-65, MASTER section 9).

L'Execution Gateway est le **seul** composant autorise a ecrire chez le
broker (MASTER section 22). Ces enumerations decrivent ce qui circule sur ce
chemin unique.
"""

from enum import StrEnum


class OrderSide(StrEnum):
    """Sens de l'ordre envoye au broker (PLAN section 63)."""

    BUY = "BUY"
    SELL = "SELL"


class OrderType(StrEnum):
    """Type d'ordre.

    MARKET : execute immediatement au prix courant.
    LIMIT  : reste pending jusqu'a ce que le prix atteigne le niveau demande
             (reserve du risque des le placement, sheet section 30).
    """

    MARKET = "MARKET"
    LIMIT = "LIMIT"


class OrderStatus(StrEnum):
    """Cycle de vie d'un ordre (PLAN section 61).

    UNKNOWN est un etat de securite : la reponse du broker n'est jamais
    arrivee. On ne rejoue **jamais** un ordre dans cet etat, on le
    reconcilie (PLAN section 65) — un retry aveugle doublerait la position.
    """

    PENDING = "PENDING"
    SUBMITTED = "SUBMITTED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    UNKNOWN = "UNKNOWN"

    @property
    def is_terminal(self) -> bool:
        return self in {
            OrderStatus.FILLED,
            OrderStatus.CANCELLED,
            OrderStatus.REJECTED,
            OrderStatus.EXPIRED,
        }


class ExecutionOutcome(StrEnum):
    """Issue d'une requete d'execution.

    DUPLICATE : la requete avait deja ete traitee ; le meme resultat est
    renvoye sans nouvel appel broker (idempotence, PLAN section 64).
    """

    EXECUTED = "EXECUTED"
    DUPLICATE = "DUPLICATE"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


class DiscrepancyKind(StrEnum):
    """Ecarts detectes a la reconciliation (PLAN section 65)."""

    MISSING_LOCAL = "MISSING_LOCAL"
    MISSING_BROKER = "MISSING_BROKER"
    QUANTITY_MISMATCH = "QUANTITY_MISMATCH"
    STOP_MISMATCH = "STOP_MISMATCH"
    TARGET_MISMATCH = "TARGET_MISMATCH"


class CloseReason(StrEnum):
    """Origine d'une cloture de position (FONCTIONNEMENT section 27)."""

    STOP_HIT = "STOP_HIT"
    TARGET_HIT = "TARGET_HIT"
    STRATEGY_CLOSE = "STRATEGY_CLOSE"
    RISK_EVENT = "RISK_EVENT"
    BROKER = "BROKER"
