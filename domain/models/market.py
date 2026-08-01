"""Donnees de marche : bougies OHLC (PLAN sections 22 et 24).

Le modele `Candle` est le contrat d'entree de tout le Technical Engine.
`is_closed` distingue une bougie cloturee d'une bougie en cours de formation :
les analyses structurelles n'utilisent **jamais** une bougie non cloturee
(PLAN section 24).
"""

from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from domain.enums import Timeframe
from domain.models.common import FiniteDecimal, Pair, Price, UtcDatetime


class Candle(BaseModel):
    """Bougie OHLC normalisee (PLAN section 22).

    Identite d'ingestion : `(pair, timeframe, open_time, source)`.

    La duree `close_time - open_time` n'est volontairement pas contrainte a la
    duree nominale du timeframe : les bougies partielles de week-end et les
    conventions broker varient (a fixer apres l'audit broker de la phase 0).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    pair: Pair
    timeframe: Timeframe
    open_time: UtcDatetime
    close_time: UtcDatetime
    open: Price
    high: Price
    low: Price
    close: Price
    #: Volume ou tick volume selon la source ; le spot Forex n'a pas de volume
    #: centralise (strategie technique section 7).
    volume: FiniteDecimal | None = None
    source: str = Field(min_length=1)
    is_closed: bool = True

    @model_validator(mode="after")
    def _check_coherence(self) -> Self:
        if self.close_time <= self.open_time:
            msg = "bougie invalide : close_time doit etre posterieur a open_time"
            raise ValueError(msg)
        body_low = min(self.open.value, self.close.value)
        body_high = max(self.open.value, self.close.value)
        if self.low.value > body_low or self.high.value < body_high:
            msg = (
                "bougie invalide : OHLC incoherent "
                f"(o={self.open} h={self.high} l={self.low} c={self.close})"
            )
            raise ValueError(msg)
        if self.volume is not None and self.volume < 0:
            msg = "bougie invalide : volume negatif"
            raise ValueError(msg)
        return self

    # -- proprietes derivees (Decimal exact) ------------------------------

    @property
    def is_bullish(self) -> bool:
        return self.close.value > self.open.value

    @property
    def is_bearish(self) -> bool:
        return self.close.value < self.open.value

    @property
    def body(self) -> Decimal:
        """Taille absolue du corps."""
        return abs(self.close.value - self.open.value)

    @property
    def body_high(self) -> Decimal:
        return max(self.open.value, self.close.value)

    @property
    def body_low(self) -> Decimal:
        return min(self.open.value, self.close.value)

    @property
    def candle_range(self) -> Decimal:
        """Amplitude haut-bas complete."""
        return self.high.value - self.low.value

    @property
    def upper_wick(self) -> Decimal:
        return self.high.value - self.body_high

    @property
    def lower_wick(self) -> Decimal:
        return self.body_low - self.low.value


class PriceInterval(BaseModel):
    """Intervalle de prix generique `[low, high]`.

    Sert d'interface minimale au Confirmation Engine en attendant le modele
    `Zone` complet du Zone Engine (phase 3) : « les zones sont des intervalles
    de prix, pas des lignes exactes » (strategie technique section 5).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    low: Price
    high: Price

    @model_validator(mode="after")
    def _check_order(self) -> Self:
        if self.low.value >= self.high.value:
            msg = f"intervalle invalide : low >= high ({self.low} >= {self.high})"
            raise ValueError(msg)
        return self

    def contains(self, price: Price) -> bool:
        return self.low.value <= price.value <= self.high.value
