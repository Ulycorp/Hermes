"""Suivi d'une position ouverte (PLAN sections 94 et 101).

    « A chaque update broker : price, PnL, stop distance, target distance.
      Persist snapshots a frequence raisonnable. » (PLAN section 94)

`MAE` et `MFE` (excursions adverse et favorable maximales) sont accumulees
sur la position elle-meme, pas seulement dans les instantanes : le post-trade
(PLAN section 101) en a besoin meme si des instantanes ont ete purges.

Les distances sont exprimees en **unites de cotation** et le PnL latent en
devise de cotation : sans taux de change, convertir vers la devise de compte
serait une invention (meme choix qu'au Portfolio MCP).
"""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import Direction
from domain.models.common import (
    SCHEMA_VERSION,
    CurrencyCode,
    DomainEntity,
    FiniteDecimal,
    Pair,
    Price,
    SemVer,
    UtcDatetime,
)


class PositionSnapshot(DomainEntity):
    """Photo d'une position a un instant (PLAN section 94).

    Immuable par construction : un instantane n'est jamais corrige, un
    nouveau est pris. C'est ce qui permet de reconstruire un chemin de prix
    fiable en post-trade.
    """

    position_id: str = Field(min_length=1)
    pair: Pair
    direction: Direction
    at: UtcDatetime
    #: Prix de reference : cloture de la derniere bougie **cloturee**.
    mark: Price
    mark_time: UtcDatetime
    entry: Price
    stop: Price | None = None
    target: Price | None = None
    quantity: FiniteDecimal = Field(ge=0)
    #: PnL latent, en devise de cotation de la paire.
    unrealized_pnl: FiniteDecimal
    pnl_currency: CurrencyCode
    #: Distances absolues au stop et a l'objectif, en unites de cotation.
    stop_distance: FiniteDecimal | None = None
    target_distance: FiniteDecimal | None = None
    #: Progression vers l'objectif, en multiples de R (risque initial).
    r_multiple: FiniteDecimal | None = None


class PositionExcursion(BaseModel):
    """Excursions extremes d'une position (PLAN section 101)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: SemVer = SCHEMA_VERSION
    #: Excursion adverse maximale, en unites de cotation (toujours >= 0).
    mae: FiniteDecimal = Field(default=Decimal(0), ge=0)
    #: Excursion favorable maximale, en unites de cotation (toujours >= 0).
    mfe: FiniteDecimal = Field(default=Decimal(0), ge=0)
    mae_at: UtcDatetime | None = None
    mfe_at: UtcDatetime | None = None
    #: MAE et MFE exprimees en multiples du risque initial, si le stop existe.
    mae_r: FiniteDecimal | None = None
    mfe_r: FiniteDecimal | None = None

    @property
    def observed(self) -> bool:
        return self.mae_at is not None or self.mfe_at is not None


class PositionHealth(BaseModel):
    """Etat de sante d'une position, calcule a chaque tour de monitoring.

    Aucun verdict de trading : ce sont des mesures. Decider `HOLD`, `MODIFY`
    ou `CLOSE` appartient a Hermes (invariant 1).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    position_id: str = Field(min_length=1)
    pair: Pair
    snapshot: PositionSnapshot
    excursion: PositionExcursion
    #: Fraction du chemin entree -> stop deja parcourue (0 = a l'entree,
    #: 1 = au stop). `None` sans stop connu.
    stop_proximity: FiniteDecimal | None = None
    #: Idem vers l'objectif.
    target_proximity: FiniteDecimal | None = None
    warnings: list[str] = Field(default_factory=list)


__all__ = ["PositionExcursion", "PositionHealth", "PositionSnapshot"]
