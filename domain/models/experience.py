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

Le vecteur s'est enrichi du contexte de journee (plan section 16.1) : sans
lui, aucune statistique par session, par phase ou par driver n'est possible,
et le critere de fin de la section 16.7 (« chaque decision importante est
analysable par session et setup ») reste hors de portee.
"""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from domain.enums import (
    Direction,
    DowRegime,
    DriverType,
    PostNewsState,
    TimeStopVerdict,
    TradeOutcome,
    TradingPhase,
    VolatilityState,
)
from domain.models.common import (
    SCHEMA_VERSION,
    DomainEntity,
    FiniteDecimal,
    Pair,
    Score,
    SemVer,
    UtcDatetime,
)
from domain.models.routine import MAX_WATCHLIST_SIZE

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: En deca, l'echantillon ne permet aucune conclusion (PLAN section 108).
MIN_RELIABLE_SAMPLE = 20

#: Fenetre d'entree effective, en heure de la place, telle que le calendrier
#: l'a rendue (`08:00-12:00`). Le motif interdit le texte libre : le champ
#: reste une donnee, et l'heure locale ne se calcule jamais ici — elle vient
#: de `TradingCalendarService` (plan section 3.10).
EntryWindowLabel = Annotated[str, StringConstraints(pattern=r"^\d{2}:\d{2}-\d{2}:\d{2}$")]

#: Positions relatives aux niveaux de la carte intraday (plan sections 9.2,
#: 9.3 et 9.6). Litteraux et non enumerations tant que `domain/enums/` n'en
#: porte pas : le vocabulaire appartient au document, pas a ce module.
#:
#: Le suffixe `_UNAVAILABLE` dit « la source existait et n'a rien pu dire » ;
#: c'est une information, alors que `None` dit « personne n'a regarde ».
VwapContext = Literal["ABOVE_VWAP", "AT_VWAP", "BELOW_VWAP", "VWAP_UNAVAILABLE"]
PdhPdlContext = Literal["ABOVE_PDH", "INSIDE_PREVIOUS_RANGE", "BELOW_PDL", "PDH_PDL_UNAVAILABLE"]
AsiaRangeContext = Literal[
    "ABOVE_ASIA_RANGE", "INSIDE_ASIA_RANGE", "BELOW_ASIA_RANGE", "ASIA_RANGE_UNAVAILABLE"
]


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
    #: Valeur d'`IntradaySetupType` ou nom d'un setup classique : le vocabulaire
    #: des setups vit dans deux enumerations, le vecteur les accueille toutes.
    setup_type: str | None = None
    timeframes: list[str] = Field(default_factory=list)
    atr_percentile: FiniteDecimal | None = None
    volatility_state: VolatilityState | None = None

    #: Geometrie du setup.
    planned_rr: FiniteDecimal | None = None
    #: Distance a la zone la plus proche entre entree et objectif, en ATR.
    nearest_obstacle_atr: FiniteDecimal | None = None

    #: Contexte d'execution. Valeur de `TradingSession`, portee en chaine
    #: parce que la ligne SQL la restitue ainsi.
    session: str | None = None
    #: Minutes jusqu'a la publication macro la plus proche, si connue.
    macro_proximity_minutes: int | None = None

    # -- Contexte de journee (plan section 16.1) -------------------------
    #
    # Les quinze champs de la section 16.1 sont **tous facultatifs** et
    # valent `None` par defaut. Ce `None` a un sens precis et un seul :
    # *« trade anterieur a l'enrichissement day trading »*. Il ne signifie
    # jamais « absent » ni « neutre » : quand une source existait sans rien
    # pouvoir dire, le champ porte sa valeur explicite (`VWAP_UNAVAILABLE`,
    # `DriverType.NONE`, ...). Confondre les deux ferait passer un historique
    # non enrichi pour un historique sans contexte, et les statistiques
    # segmentees compteraient des trades qu'elles n'ont pas le droit de
    # compter.

    #: Journee logique du trade (23h00 -> 22h59:59 Paris).
    trading_day_id: UUID | None = None
    trading_phase: TradingPhase | None = None
    #: Jour de la semaine de la journee logique, convention `date.weekday()` :
    #: 0 = lundi ... 6 = dimanche. Le dimanche existe : la journee logique du
    #: lundi commence le dimanche a 23h00 Paris.
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    driver_of_day: DriverType | None = None
    #: Rang de la paire dans la watchlist du matin (1 = premiere).
    watchlist_rank: int | None = Field(default=None, ge=1, le=MAX_WATCHLIST_SIZE)
    entry_window: EntryWindowLabel | None = None
    #: Secondes restant avant le flat obligatoire au moment de l'entree.
    time_to_flat: int | None = Field(default=None, ge=0)
    #: Secondes separant l'entree du blackout le plus proche.
    blackout_distance: int | None = Field(default=None, ge=0)
    vwap_context: VwapContext | None = None
    pdh_pdl_context: PdhPdlContext | None = None
    asia_range_context: AsiaRangeContext | None = None
    post_news_context: PostNewsState | None = None
    time_stop_result: TimeStopVerdict | None = None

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
    "AsiaRangeContext",
    "EntryWindowLabel",
    "FailureMode",
    "PdhPdlContext",
    "SimilarTradesQuery",
    "SimilarTradesResponse",
    "TradeFeatures",
    "VwapContext",
]
