"""Vocabulaire des agents analystes (PLAN sections 83 et 151, MASTER section 4)."""

from enum import StrEnum


class StatementKind(StrEnum):
    """Nature d'un enonce d'analyste (PLAN section 83).

    La distinction est obligatoire : un fait se verifie, une inference se
    discute, une hypothese se teste. Les melanger est precisement ce qui
    permet a un LLM de faire passer une invention pour une donnee.
    """

    FACT = "FACT"
    INFERENCE = "INFERENCE"
    HYPOTHESIS = "HYPOTHESIS"


class AgentRunStatus(StrEnum):
    """Issue d'une execution d'agent (PLAN section 151).

    Timeout, JSON invalide, contradiction interne ou echec d'outil ne
    produisent jamais un rapport devine : l'execution est
    `ANALYSIS_INCOMPLETE` et Hermes ne peut pas decider TRADE dessus.
    """

    COMPLETED = "COMPLETED"
    ANALYSIS_INCOMPLETE = "ANALYSIS_INCOMPLETE"


class FundamentalBias(StrEnum):
    """Biais directionnel d'une these fondamentale (MASTER section 4.1)."""

    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    NEUTRAL = "NEUTRAL"
