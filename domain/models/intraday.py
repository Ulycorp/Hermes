"""Contrats de la carte des niveaux intraday et des setups (plan section 9).

La carte intraday est le referentiel de prix de la journee : PDH/PDL, bornes
du range asiatique, extremes de session, zones H4 heritees de la nuit, VWAP.
Elle est **descriptive** : elle dit ou sont les niveaux, jamais s'il faut les
trader. L'arbitrage appartient a Hermes, le veto au Risk Engine.

Deux invariants portes par les modeles eux-memes :

- **une donnee absente reste absente.** `SessionVwap` ne peut pas porter de
  valeur si son statut n'est pas `FRESH` : le volume du spot Forex est un
  volume broker, souvent absent ou constant, et un VWAP calcule sur un volume
  invente serait un niveau que personne ne regarde (section 9.6) ;
- **un candidat n'est pas un ordre.** `IntradaySetupCandidate` porte ce qui a
  ete verifie (`confirmations`) et ce qui n'a pas pu l'etre (`warnings`) ; il
  ne porte ni taille, ni verdict, et le R/R qu'il expose est informatif — le
  Risk Engine recalcule toujours le sien.
"""

from datetime import date
from decimal import Decimal
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import (
    DataQualityStatus,
    Direction,
    IntradayLevelType,
    IntradaySetupType,
    NoTradeReason,
    OvernightZoneStatus,
    Timeframe,
)
from domain.models.common import (
    SCHEMA_VERSION,
    FiniteDecimal,
    Pair,
    Price,
    Score,
    SemVer,
    UtcDatetime,
)
from domain.models.routine import SessionRange

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: Cote du carnet ou dorment les stops : au-dessus d'un plus haut, en dessous
#: d'un plus bas. Litteral et non enum tant que `domain/enums/` n'en porte
#: pas : le vocabulaire appartient au document, pas a ce module.
PoolSide = Literal["ABOVE", "BELOW"]

#: Verdicts de l'evaluation de cible (section 9.12). `TARGET_ADJUSTED` dit que
#: la cible a ete ramenee avant le flat ; il ne dit pas que le trade est bon.
TargetVerdict = Literal["TARGET_OK", "TARGET_ADJUSTED", "NO_TRADE"]


class IntradayLevel(BaseModel):
    """Un niveau de la carte du jour (plan sections 9.1 a 9.5).

    L'identite metier d'un niveau est `(pair, valid_for, type)` : il n'y a
    qu'un PDH par paire et par journee. Aucun identifiant aleatoire n'est
    genere, pour que deux constructions de la meme carte sur les memes bougies
    soient identiques octet pour octet.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    pair: Pair
    type: IntradayLevelType
    price: Price
    #: Journee de trading pour laquelle le niveau fait autorite.
    valid_for: date
    #: Timeframe des bougies ayant servi au calcul ; None pour un niveau
    #: derive (VWAP, zone) qui ne vient pas d'une serie unique.
    source_timeframe: Timeframe | None = None
    #: Force relative du niveau quand elle est mesurable (score de zone) ;
    #: absente pour un extreme brut, qui n'a pas de score.
    score: Score | None = None
    #: Zone d'origine pour un niveau H4 herite de la nuit.
    zone_id: UUID | None = None
    computed_at: UtcDatetime
    touched_at: UtcDatetime | None = None
    broken_at: UtcDatetime | None = None

    @model_validator(mode="after")
    def _check_lifecycle(self) -> Self:
        if (
            self.touched_at is not None
            and self.broken_at is not None
            and self.broken_at < self.touched_at
        ):
            msg = "niveau incoherent : cassure anterieure au premier contact"
            raise ValueError(msg)
        return self

    @property
    def is_broken(self) -> bool:
        return self.broken_at is not None

    def distance_to(self, price: Price) -> Decimal:
        return self.price.distance_to(price)


class SessionVwap(BaseModel):
    """VWAP de session et sa qualite de donnee (plan section 9.6).

    Le spot Forex n'a pas de volume centralise : la seule mesure disponible
    est le volume broker de `Candle.volume`, parfois absent, parfois constant
    (donc synthetique). Le modele refuse de porter une valeur des que le
    statut n'est pas `FRESH` — c'est le `VWAP_UNAVAILABLE` du document, rendu
    non contournable.

    Rappel du document : « VWAP ne declenche jamais seul. »
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    pair: Pair
    trading_date: date
    value: Price | None = None
    status: DataQualityStatus = DataQualityStatus.MISSING
    #: Nombre de bougies effectivement pondereees.
    samples: int = Field(default=0, ge=0)
    computed_at: UtcDatetime
    #: Motif lisible quand le statut n'est pas `FRESH` (volume absent, nul,
    #: constant, echantillon trop court).
    reason: str | None = None

    @model_validator(mode="after")
    def _check_value_matches_status(self) -> Self:
        if self.status is DataQualityStatus.FRESH and self.value is None:
            msg = "VWAP incoherent : statut FRESH sans valeur"
            raise ValueError(msg)
        if self.status is not DataQualityStatus.FRESH and self.value is not None:
            msg = f"VWAP incoherent : valeur portee avec le statut {self.status.value}"
            raise ValueError(msg)
        return self

    @property
    def is_usable(self) -> bool:
        return self.status.is_usable


class OvernightZoneOutcome(BaseModel):
    """Sort d'une zone H4 pendant la nuit (plan section 9.5).

    `BROKEN` se juge **sur la cloture** uniquement : une meche qui traverse la
    zone et revient est une reaction, pas une cassure (TECH-011).
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    zone_id: UUID
    status: OvernightZoneStatus = OvernightZoneStatus.ACTIVE
    touched_at: UtcDatetime | None = None
    #: Prix qui a fixe le statut : cloture qui casse, cloture qui rejette, ou
    #: extreme atteint dans la zone au premier contact. None si `ACTIVE`.
    price: Price | None = None

    @model_validator(mode="after")
    def _check_active_is_untouched(self) -> Self:
        if self.status is OvernightZoneStatus.ACTIVE and (
            self.touched_at is not None or self.price is not None
        ):
            msg = "zone ACTIVE incoherente : aucun contact ne doit etre date"
            raise ValueError(msg)
        return self


class LiquidityPool(BaseModel):
    """Poche de liquidite : la ou dorment les stops (plan sections 9.8, 9.11).

    Un pool n'est pas une zone : c'est un prix derriere lequel un stop doit se
    placer pour ne pas etre chasse. `side` dit de quel cote du prix il se
    trouve, jamais dans quel sens trader.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    pair: Pair
    price: Price
    side: PoolSide
    level_type: IntradayLevelType


class IntradaySetupCandidate(BaseModel):
    """Candidat produit par un detecteur de setup (plan sections 9.7 a 9.10).

    Ce n'est ni une decision, ni une proposition de trade : c'est le constat
    qu'une geometrie decrite par le document est presente. `confirmations`
    liste les conditions verifiees, `warnings` celles qui n'ont pas pu l'etre
    faute de donnee — jamais une condition supposee vraie.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    pair: Pair
    setup_type: IntradaySetupType
    direction: Direction
    entry: Price
    stop: Price
    suggested_target: Price | None = None
    confirmations: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    #: Elements chiffres qui nourriront le score de qualite, en chaines pour
    #: preserver la precision decimale a la serialisation.
    quality_inputs: dict[str, str] = Field(default_factory=dict)
    detected_at: UtcDatetime

    @model_validator(mode="after")
    def _check_geometry(self) -> Self:
        entry = self.entry.value
        stop = self.stop.value
        if self.direction is Direction.LONG and stop >= entry:
            msg = f"setup LONG incoherent : stop {stop} au-dessus de l'entree {entry}"
            raise ValueError(msg)
        if self.direction is Direction.SHORT and stop <= entry:
            msg = f"setup SHORT incoherent : stop {stop} sous l'entree {entry}"
            raise ValueError(msg)
        if self.suggested_target is None:
            return self
        target = self.suggested_target.value
        if self.direction is Direction.LONG and target <= entry:
            msg = f"setup LONG incoherent : cible {target} sous l'entree {entry}"
            raise ValueError(msg)
        if self.direction is Direction.SHORT and target >= entry:
            msg = f"setup SHORT incoherent : cible {target} au-dessus de l'entree {entry}"
            raise ValueError(msg)
        return self

    @property
    def risk_distance(self) -> Decimal:
        """Distance a l'invalidation, en unites de cotation."""
        return abs(self.entry.value - self.stop.value)

    @property
    def reward_risk(self) -> Decimal | None:
        """R/R informatif. Le Risk Engine recalcule toujours le sien (§51)."""
        if self.suggested_target is None or self.risk_distance == 0:
            return None
        return abs(self.suggested_target.value - self.entry.value) / self.risk_distance


class IntradayMap(BaseModel):
    """Carte des niveaux du jour (plan section 9.1).

    Les niveaux sont deterministes : memes bougies + meme configuration =
    memes prix, memes types, meme ordre. Seul `asia_range`, entite persistee,
    porte un identifiant propre.

    Les sources absentes ne disparaissent pas de la carte : elles remontent
    dans `warnings`, nommees. Une carte incomplete doit se voir.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    pair: Pair
    trading_date: date
    levels: tuple[IntradayLevel, ...] = ()
    asia_range: SessionRange | None = None
    session_vwap: SessionVwap | None = None
    overnight_outcomes: tuple[OvernightZoneOutcome, ...] = ()
    liquidity_pools: tuple[LiquidityPool, ...] = ()
    generated_at: UtcDatetime
    warnings: tuple[str, ...] = ()
    engine_version: SemVer
    config_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    def level(self, level_type: IntradayLevelType) -> IntradayLevel | None:
        """Niveau d'un type donne ; None s'il n'a pas pu etre calcule."""
        return next((level for level in self.levels if level.type is level_type), None)

    def levels_of(self, *types: IntradayLevelType) -> tuple[IntradayLevel, ...]:
        wanted = set(types)
        return tuple(level for level in self.levels if level.type in wanted)

    def levels_above(self, price: Price) -> tuple[IntradayLevel, ...]:
        """Niveaux au-dessus du prix, du plus proche au plus lointain."""
        above = [level for level in self.levels if level.price.value > price.value]
        return tuple(sorted(above, key=lambda level: level.price.value))

    def levels_below(self, price: Price) -> tuple[IntradayLevel, ...]:
        """Niveaux sous le prix, du plus proche au plus lointain."""
        below = [level for level in self.levels if level.price.value < price.value]
        return tuple(sorted(below, key=lambda level: level.price.value, reverse=True))


class IntradayTargetEvaluation(BaseModel):
    """Verdict de faisabilite d'une cible avant le flat (plan section 9.12).

    Le flat quotidien est une contrainte physique : une cible qui demande six
    heures alors qu'il en reste deux n'est pas une cible, c'est un espoir. Le
    modele expose les deux durees pour que le refus soit verifiable.

    `reward_risk` est calcule sur la cible retenue. Il n'est jamais « sauve »
    en rapprochant le stop : degrader l'invalidation pour tenir un ratio
    reviendrait a truquer la mesure (sheet section 58).
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    pair: Pair
    direction: Direction
    entry: Price
    stop: Price
    requested_target: Price | None = None
    target: Price | None = None
    reward_risk: FiniteDecimal | None = None
    time_to_flat_seconds: int = Field(ge=0)
    #: None quand aucune vitesse de progression n'est estimable : on ne
    #: conclut alors jamais que la cible est atteignable.
    estimated_time_to_target_seconds: int | None = Field(default=None, ge=0)
    verdict: TargetVerdict
    reasons: tuple[NoTradeReason, ...] = ()
    warnings: tuple[str, ...] = ()
    evaluated_at: UtcDatetime

    @model_validator(mode="after")
    def _check_verdict(self) -> Self:
        if self.verdict == "NO_TRADE":
            if not self.reasons:
                msg = "verdict NO_TRADE sans code de refus : refuse"
                raise ValueError(msg)
            return self
        if self.target is None:
            msg = f"verdict {self.verdict} sans cible retenue"
            raise ValueError(msg)
        return self

    @property
    def is_tradable(self) -> bool:
        return self.verdict != "NO_TRADE"


__all__ = [
    "IntradayLevel",
    "IntradayMap",
    "IntradaySetupCandidate",
    "IntradayTargetEvaluation",
    "LiquidityPool",
    "OvernightZoneOutcome",
    "PoolSide",
    "SessionVwap",
    "TargetVerdict",
]
