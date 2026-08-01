"""Recherche d'experiences similaires (PLAN sections 105-108, MASTER section 19).

    « Ne jamais remplacer les statistiques structurees par une simple
      similarite semantique. » (MASTER section 47)

Le vecteur de caracteristiques est **structure** : chaque champ est une
donnee calculee ou enumeree, jamais un texte libre. C'est ce qui permet une
recherche par filtres SQL exacts (PLAN section 106) et des statistiques
opposables. Les embeddings, s'ils arrivent un jour, ne serviront qu'aux
textes (theses, rapports, lecons) — PLAN section 107.

`SimilarTradesResponse` porte toujours son `sample_size` et un avertissement
quand l'echantillon est faible : une esperance calculee sur trois trades
n'est pas une esperance, et Hermes doit le voir avant d'en tirer quoi que ce
soit.
"""

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import Direction, DowRegime, TradeOutcome, VolatilityState
from domain.models.common import (
    SCHEMA_VERSION,
    DomainEntity,
    FiniteDecimal,
    Pair,
    Score,
    SemVer,
    UtcDatetime,
)

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: En deca, l'echantillon ne permet aucune conclusion (PLAN section 108).
MIN_RELIABLE_SAMPLE = 20


class TradeFeatures(DomainEntity):
    """Vecteur structure d'un trade clos (PLAN section 105).

    Indexe a la cloture (MASTER section 46, etape 13). Tous les champs sont
    facultatifs sauf l'identite : un trade dont on ignore le regime macro
    reste comparable sur les autres axes, et `None` se filtre explicitement.
    """

    position_id: str = Field(min_length=1)
    pair: Pair
    direction: Direction
    closed_at: UtcDatetime

    #: Contexte fondamental au moment de la decision.
    fundamental_regime: str | None = None
    fundamental_score: Score | None = None

    #: Contexte technique, tel que calcule par les moteurs.
    technical_regime: DowRegime | None = None
    setup_type: str | None = None
    timeframes: list[str] = Field(default_factory=list)
    atr_percentile: FiniteDecimal | None = None
    volatility_state: VolatilityState | None = None

    #: Geometrie du setup.
    planned_rr: FiniteDecimal | None = None
    #: Distance a la zone la plus proche entre entree et objectif, en ATR.
    nearest_obstacle_atr: FiniteDecimal | None = None

    #: Contexte d'execution.
    session: str | None = None
    #: Minutes jusqu'a la publication macro la plus proche, si connue.
    macro_proximity_minutes: int | None = None

    #: Resultat.
    outcome: TradeOutcome
    realized_r: FiniteDecimal | None = None
    decision_quality: Score | None = None


class SimilarTradesQuery(BaseModel):
    """Criteres de recherche (PLAN section 106) : filtres structures d'abord."""

    model_config = _FROZEN

    pair: Pair | None = None
    direction: Direction | None = None
    setup_type: str | None = None
    technical_regime: DowRegime | None = None
    volatility_state: VolatilityState | None = None
    fundamental_regime: str | None = None
    #: Tolerance sur le score fondamental (recherche par proximite).
    fundamental_score: Score | None = None
    fundamental_score_tolerance: int = Field(default=15, ge=0, le=100)
    limit: int = Field(default=200, ge=1, le=1000)


class FailureMode(BaseModel):
    """Mode d'echec recurrent observe dans l'echantillon."""

    model_config = _FROZEN

    label: str = Field(min_length=1)
    occurrences: int = Field(ge=1)


class SimilarTradesResponse(BaseModel):
    """Statistiques d'un echantillon comparable (PLAN section 108).

    Toutes les valeurs sont `None` quand l'echantillon est vide : une
    esperance de 0 sur zero trade serait un mensonge arithmetique.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    sample_size: int = Field(ge=0)
    win_rate: FiniteDecimal | None = None
    expectancy_r: FiniteDecimal | None = None
    avg_r: FiniteDecimal | None = None
    #: Pire serie cumulee de l'echantillon, en R (toujours <= 0).
    max_drawdown_sample: FiniteDecimal | None = None
    common_failure_modes: list[FailureMode] = Field(default_factory=list)
    #: Lecons **validees** seulement : une observation n'est pas une preuve.
    validated_lessons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    @property
    def reliable(self) -> bool:
        return self.sample_size >= MIN_RELIABLE_SAMPLE


__all__ = [
    "MIN_RELIABLE_SAMPLE",
    "FailureMode",
    "SimilarTradesQuery",
    "SimilarTradesResponse",
    "TradeFeatures",
]
