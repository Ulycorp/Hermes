"""Configuration du Zone Engine.

Tous les coefficients que les documents declarent « a valider par backtest »
(le `k` du buffer ATR, la distance de regroupement, les poids du score) sont
ici, avec des valeurs initiales documentees et **non presumees optimales**
(strategie technique sections 5 et 32) — backlog P3-001.

Configuration figee, avec empreinte SHA256 : deux cartes portant la meme
empreinte ont ete calculees avec exactement les memes parametres.
"""

import hashlib
from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import STRUCTURAL_TIMEFRAMES, Timeframe, ZoneStatus

_FROZEN = ConfigDict(extra="forbid", frozen=True)


class LevelConfig(BaseModel):
    """Extraction des niveaux candidats (PLAN section 37)."""

    model_config = _FROZEN

    #: Consolidation : fenetre glissante dont l'amplitude totale reste sous
    #: ce multiple d'ATR.
    consolidation_window: int = Field(default=5, ge=2)
    consolidation_max_range_atr: Decimal = Field(default=Decimal("1.0"), gt=0)
    #: Breakout origin : bougie dont l'amplitude atteint ce multiple d'ATR.
    impulse_min_atr: Decimal = Field(default=Decimal("1.5"), gt=0)
    #: Reaction cluster : meche dominante atteignant ce multiple d'ATR.
    reaction_min_wick_atr: Decimal = Field(default=Decimal("0.5"), gt=0)
    #: Sources activees. Desactiver une source est un choix de calibration.
    enable_consolidations: bool = True
    enable_breakout_origins: bool = True
    enable_reactions: bool = True


class ClusterConfig(BaseModel):
    """Regroupement des niveaux proches (PLAN section 38).

    Volontairement simple : `distance(a, b) <= k x ATR`, pas de ML.
    `max_width_atr` empeche l'effet de chaine du regroupement par proximite
    (une derive continue de niveaux fusionnerait sinon en une zone geante).
    """

    model_config = _FROZEN

    merge_distance_atr: Decimal = Field(default=Decimal("0.5"), gt=0)
    max_width_atr: Decimal = Field(default=Decimal("2.0"), gt=0)

    @model_validator(mode="after")
    def _check_widths(self) -> Self:
        if self.merge_distance_atr > self.max_width_atr:
            msg = "merge_distance_atr ne peut pas depasser max_width_atr"
            raise ValueError(msg)
        return self


class BoundsConfig(BaseModel):
    """Largeur de zone (PLAN section 39) : etendue des niveaux +/- buffer ATR.

    Un cluster d'un seul niveau donne exactement `centre +/- buffer`.
    """

    model_config = _FROZEN

    atr_buffer_factor: Decimal = Field(default=Decimal("0.25"), gt=0)


class InteractionConfig(BaseModel):
    """Detection des touches, reactions et cassures.

    Une cassure est definie en **cloture** (strategie technique section 14.2 :
    « cassure + cloture hors zone »), pas sur une meche : une meche qui
    traverse puis revient est une reaction, pas une rupture.
    """

    model_config = _FROZEN

    break_buffer_atr: Decimal = Field(default=Decimal("0.25"), ge=0)
    #: Amplitude minimale du mouvement de rejet pour compter une reaction.
    reaction_min_move_atr: Decimal = Field(default=Decimal("0.5"), gt=0)
    #: Nombre de bougies observees apres une touche pour mesurer la reaction.
    reaction_lookahead: int = Field(default=5, ge=1)


class ScoringConfig(BaseModel):
    """Ponderation du score de zone (PLAN section 40).

    Poids de depart, a valider par backtest. Les sous-scores normalises sont
    toujours conserves pour l'audit.
    """

    model_config = _FROZEN

    weight_timeframe: Decimal = Field(default=Decimal("0.30"), ge=0)
    weight_touch_count: Decimal = Field(default=Decimal("0.20"), ge=0)
    weight_reaction: Decimal = Field(default=Decimal("0.15"), ge=0)
    weight_recency: Decimal = Field(default=Decimal("0.15"), ge=0)
    weight_confluence: Decimal = Field(default=Decimal("0.15"), ge=0)
    weight_role_flip: Decimal = Field(default=Decimal("0.05"), ge=0)

    #: Hierarchie imposee : Weekly > Daily > H4 > H1 (strategie §5).
    timeframe_weights: dict[Timeframe, Decimal] = Field(
        default_factory=lambda: {
            Timeframe.W1: Decimal("1.00"),
            Timeframe.D1: Decimal("0.75"),
            Timeframe.H4: Decimal("0.50"),
            Timeframe.H1: Decimal("0.30"),
            Timeframe.M30: Decimal("0.20"),
            Timeframe.M15: Decimal("0.15"),
            Timeframe.M5: Decimal("0.10"),
            Timeframe.M1: Decimal("0.05"),
        }
    )
    #: Nombre de touches au-dela duquel le sous-score sature.
    touch_saturation: int = Field(default=5, ge=1)
    #: Amplitude de reaction (en ATR) au-dela de laquelle le sous-score sature.
    reaction_saturation_atr: Decimal = Field(default=Decimal("3.0"), gt=0)
    #: Decroissance lineaire de la recence sur ce nombre de bougies.
    recency_span_candles: int = Field(default=120, ge=1)

    @model_validator(mode="after")
    def _check_weights(self) -> Self:
        total = (
            self.weight_timeframe
            + self.weight_touch_count
            + self.weight_reaction
            + self.weight_recency
            + self.weight_confluence
            + self.weight_role_flip
        )
        if total <= 0:
            msg = "la somme des poids de score doit etre strictement positive"
            raise ValueError(msg)
        return self

    def timeframe_weight(self, timeframe: Timeframe) -> Decimal:
        return self.timeframe_weights.get(timeframe, Decimal("0.10"))


class LifecycleConfig(BaseModel):
    """Statuts et invalidation (PLAN sections 36 et 38)."""

    model_config = _FROZEN

    #: Nombre de touches a partir duquel une zone passe de CANDIDATE a ACTIVE.
    min_touches_active: int = Field(default=2, ge=1)
    #: Sans aucune interaction depuis ce nombre de bougies -> EXPIRED.
    expiry_candles: int = Field(default=250, ge=1)


class ZoneEngineConfig(BaseModel):
    """Configuration complete du Zone Engine."""

    model_config = _FROZEN

    levels: LevelConfig = LevelConfig()
    cluster: ClusterConfig = ClusterConfig()
    bounds: BoundsConfig = BoundsConfig()
    interaction: InteractionConfig = InteractionConfig()
    scoring: ScoringConfig = ScoringConfig()
    lifecycle: LifecycleConfig = LifecycleConfig()

    #: Timeframes de la carte (strategie technique section 5 : W1/D1/H4/H1).
    zone_timeframes: tuple[Timeframe, ...] = STRUCTURAL_TIMEFRAMES
    #: Bougies chargees par timeframe.
    candle_count: int = Field(default=500, ge=50, le=5000)
    #: Zones conservees par timeframe (les meilleures par score). Toute
    #: troncature est signalee dans les `warnings` : jamais de coupe muette.
    max_zones_per_timeframe: int = Field(default=12, ge=1, le=200)

    #: Statuts consideres comme de vrais obstacles (PLAN section 42).
    obstacle_statuses: tuple[ZoneStatus, ...] = (ZoneStatus.ACTIVE, ZoneStatus.FLIPPED)
    #: Marge laissee avant un obstacle pour l'objectif suggere, en ATR.
    obstacle_target_buffer_atr: Decimal = Field(default=Decimal("0.10"), ge=0)

    @model_validator(mode="after")
    def _check_timeframes(self) -> Self:
        if not self.zone_timeframes:
            msg = "zone_timeframes ne peut pas etre vide"
            raise ValueError(msg)
        if len(set(self.zone_timeframes)) != len(self.zone_timeframes):
            msg = "zone_timeframes contient des doublons"
            raise ValueError(msg)
        return self

    def fingerprint(self) -> str:
        """SHA256 du dump JSON canonique de la configuration."""
        return hashlib.sha256(self.model_dump_json().encode("utf-8")).hexdigest()


DEFAULT_CONFIG = ZoneEngineConfig()
