"""Vocabulaire du Zone Engine (PLAN sections 36-37, strategie technique §5).

Les zones sont des **intervalles de prix**, jamais des lignes exactes
(strategie technique section 5).
"""

from enum import StrEnum


class ZoneType(StrEnum):
    """Role d'une zone par rapport au prix de reference du moment.

    Le type est **relatif au prix courant** : une zone situee au-dessus est
    une resistance, en dessous un support, et PIVOT lorsqu'elle contient le
    prix. Le changement de role dans le temps (ancienne resistance devenue
    support) est porte par `Zone.role_flipped` et le statut FLIPPED.
    """

    SUPPORT = "SUPPORT"
    RESISTANCE = "RESISTANCE"
    PIVOT = "PIVOT"


class ZoneStatus(StrEnum):
    """Cycle de vie d'une zone (PLAN section 36).

    CANDIDATE : detectee mais pas encore assez de reactions.
    ACTIVE    : respectee, jamais cassee en cloture.
    BROKEN    : cassee en cloture, pas encore revalidee.
    FLIPPED   : cassee puis retestee avec succes dans le role oppose.
    EXPIRED   : plus aucune interaction depuis trop longtemps.
    """

    CANDIDATE = "CANDIDATE"
    ACTIVE = "ACTIVE"
    BROKEN = "BROKEN"
    FLIPPED = "FLIPPED"
    EXPIRED = "EXPIRED"

    @property
    def is_tradeable_obstacle(self) -> bool:
        """Une zone cassee ou expiree ne bloque plus un objectif."""
        return self in {ZoneStatus.ACTIVE, ZoneStatus.FLIPPED}


class LevelOrigin(StrEnum):
    """Provenance d'un niveau candidat (PLAN section 37).

    Sources imposees : swing highs, swing lows, consolidations, breakout
    origins, reaction clusters.
    """

    SWING_HIGH = "SWING_HIGH"
    SWING_LOW = "SWING_LOW"
    CONSOLIDATION_HIGH = "CONSOLIDATION_HIGH"
    CONSOLIDATION_LOW = "CONSOLIDATION_LOW"
    BREAKOUT_ORIGIN = "BREAKOUT_ORIGIN"
    REACTION_HIGH = "REACTION_HIGH"
    REACTION_LOW = "REACTION_LOW"
