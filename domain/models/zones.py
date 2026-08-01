"""Contrats du Zone Engine (PLAN sections 36, 40-42 ; MASTER section 12).

`Zone` fait partie des interfaces critiques a stabiliser tot (PLAN §139).

Comme pour le Technical Engine, ces modeles sont des **resultats calcules** :
le Zone Engine ne raisonne pas et ne decide rien. Il repond a « ou le marche
a-t-il reagi, et qu'y a-t-il entre l'entree et l'objectif ? ».
"""

from decimal import Decimal
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import Direction, LevelOrigin, Timeframe, ZoneStatus, ZoneType
from domain.models.common import (
    SCHEMA_VERSION,
    FiniteDecimal,
    Pair,
    Price,
    Score,
    SemVer,
    UtcDatetime,
)
from domain.models.market import PriceInterval

_FROZEN = ConfigDict(extra="forbid", frozen=True)


class CandidateLevel(BaseModel):
    """Niveau significatif detecte avant regroupement (PLAN section 37).

    `confirmed_at` propage la discipline anti look-ahead de la phase 2 : un
    niveau issu d'un swing n'existe qu'a partir de la confirmation du swing.
    """

    model_config = _FROZEN

    price: Price
    origin: LevelOrigin
    #: open_time de la bougie portant le niveau.
    at: UtcDatetime
    confirmed_at: UtcDatetime
    #: Amplitude du mouvement qui a suivi, en multiples d'ATR (None si non
    #: mesurable au moment de la detection).
    impulse_atr: FiniteDecimal | None = None


class ZoneScore(BaseModel):
    """Score d'une zone et ses sous-scores (PLAN section 40).

    Les sous-scores sont conserves pour l'audit : on doit pouvoir expliquer
    *pourquoi* une zone vaut 91 et pas 60. Le score est volontairement
    **separe des regles de decision** : il informe, il ne decide pas.
    """

    model_config = _FROZEN

    total: Score
    timeframe_weight: FiniteDecimal = Field(ge=0, le=1)
    touch_count: FiniteDecimal = Field(ge=0, le=1)
    reaction_amplitude: FiniteDecimal = Field(ge=0, le=1)
    recency: FiniteDecimal = Field(ge=0, le=1)
    confluence: FiniteDecimal = Field(ge=0, le=1)
    role_flip: FiniteDecimal = Field(ge=0, le=1)


class ZoneConfluence(BaseModel):
    """Relation de confluence avec une zone d'un autre timeframe (§41).

    Les zones ne sont pas fusionnees physiquement : la relation est
    enregistree, chaque timeframe garde ses propres zones.
    """

    model_config = _FROZEN

    zone_id: UUID
    timeframe: Timeframe
    #: Largeur du recouvrement / largeur de la plus etroite des deux zones.
    overlap_ratio: FiniteDecimal = Field(ge=0, le=1)


class Zone(BaseModel):
    """Zone de prix (MASTER section 12, PLAN section 36)."""

    model_config = _FROZEN

    zone_id: UUID
    pair: Pair
    timeframe: Timeframe
    type: ZoneType
    lower_bound: Price
    upper_bound: Price
    status: ZoneStatus
    score: ZoneScore
    touch_count: int = Field(ge=0)
    reaction_count: int = Field(ge=0)
    #: Amplitude maximale d'une reaction observee sur la zone, en ATR.
    max_reaction_atr: FiniteDecimal | None = None
    role_flipped: bool = False
    level_count: int = Field(ge=1)
    origins: list[LevelOrigin] = Field(default_factory=list)
    confluence: list[ZoneConfluence] = Field(default_factory=list)
    first_seen_at: UtcDatetime
    confirmed_at: UtcDatetime
    last_touch_at: UtcDatetime | None = None
    last_reaction_at: UtcDatetime | None = None
    broken_at: UtcDatetime | None = None
    flipped_at: UtcDatetime | None = None
    algorithm_version: SemVer

    @model_validator(mode="after")
    def _check_bounds(self) -> Self:
        if self.lower_bound.value >= self.upper_bound.value:
            msg = f"zone invalide : lower >= upper ({self.lower_bound} >= {self.upper_bound})"
            raise ValueError(msg)
        return self

    @property
    def center(self) -> Decimal:
        return (self.lower_bound.value + self.upper_bound.value) / 2

    @property
    def width(self) -> Decimal:
        return self.upper_bound.value - self.lower_bound.value

    def contains(self, price: Decimal) -> bool:
        return self.lower_bound.value <= price <= self.upper_bound.value

    def overlap_with(self, other: "Zone") -> Decimal:
        """Largeur du recouvrement avec une autre zone (0 si disjointes)."""
        low = max(self.lower_bound.value, other.lower_bound.value)
        high = min(self.upper_bound.value, other.upper_bound.value)
        return max(Decimal(0), high - low)

    def as_interval(self) -> PriceInterval:
        """Vue intervalle, consommable par le Confirmation Engine (phase 2)."""
        return PriceInterval(low=self.lower_bound, high=self.upper_bound)


class TimeframeZones(BaseModel):
    """Zones d'un timeframe, triees par score decroissant."""

    model_config = _FROZEN

    timeframe: Timeframe
    #: ATR de reference ayant servi au clustering et aux buffers.
    atr: FiniteDecimal | None = None
    candle_count: int = Field(ge=0)
    level_count: int = Field(ge=0)
    zones: list[Zone] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ZoneMap(BaseModel):
    """Carte des zones multi-timeframes (MASTER section 38).

    Deterministe : memes bougies + meme configuration = meme carte, octet
    pour octet.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    pair: Pair
    as_of: UtcDatetime
    engine_version: SemVer
    config_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    #: Derniere cloture du timeframe le plus fin : sert a typer les zones.
    reference_price: Price | None = None
    timeframes: dict[Timeframe, TimeframeZones] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)

    def all_zones(self) -> list[Zone]:
        """Toutes les zones, tous timeframes confondus."""
        return [zone for view in self.timeframes.values() for zone in view.zones]


class Obstacle(BaseModel):
    """Zone situee entre une entree et un objectif (PLAN section 42)."""

    model_config = _FROZEN

    zone: Zone
    #: Distance entre l'entree et le bord proche de la zone (valeur absolue).
    distance: FiniteDecimal = Field(ge=0)
    #: Meme distance en multiples d'ATR ; None si l'ATR est indisponible.
    distance_atr: FiniteDecimal | None = None


class ObstacleReport(BaseModel):
    """Reponse de `find_obstacles` (PLAN section 42).

    Alimente le Technical Agent et le Risk Engine. Ne contient **aucune
    decision** : ni TRADE, ni WAIT, ni NO_TRADE. `suggested_target` est une
    geometrie (le prix juste avant le premier obstacle), pas un ordre.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    pair: Pair
    direction: Direction
    entry: Price
    target: Price
    stop: Price | None = None
    atr: FiniteDecimal | None = None
    obstacles: list[Obstacle] = Field(default_factory=list)
    nearest: Obstacle | None = None
    strongest: Obstacle | None = None
    #: Objectif ramene avant le premier obstacle (strategie technique §6 et
    #: §18). None si aucun obstacle, ou si l'obstacle ne laisse pas de place.
    suggested_target: Price | None = None
    #: R/R du scenario propose et R/R ramene a `suggested_target`, calcules
    #: seulement si un stop est fourni. Le Risk Engine recalcule toujours le
    #: sien : il ne fait jamais confiance a une valeur transmise (PLAN §51).
    original_rr: FiniteDecimal | None = None
    suggested_rr: FiniteDecimal | None = None
    algorithm_version: SemVer


__all__ = [
    "CandidateLevel",
    "Obstacle",
    "ObstacleReport",
    "TimeframeZones",
    "Zone",
    "ZoneConfluence",
    "ZoneMap",
    "ZoneScore",
]
