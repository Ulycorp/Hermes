"""Contrats d'entree/sortie du Portfolio MCP (MASTER section 8.4)."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import Direction
from domain.models import (
    CurrencyCode,
    FiniteDecimal,
    Money,
    Order,
    Pair,
    Position,
    Price,
    RiskState,
    UtcDatetime,
)
from engines.portfolio import ExposureRelation


class PositionQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    include_closed: bool = False


class OrderQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    active_only: bool = True


class MomentQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    at: UtcDatetime | None = None


class PositionList(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of: UtcDatetime
    positions: list[Position] = Field(default_factory=list)


class OrderList(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of: UtcDatetime
    orders: list[Order] = Field(default_factory=list)


class CurrencyExposure(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    currency: CurrencyCode
    #: Positif = exposition longue sur cette devise.
    net: FiniteDecimal
    gross: FiniteDecimal


class ExposureReport(BaseModel):
    """Exposition par devise, en unites de chaque devise.

    `method` est explicite parce qu'il change l'interpretation :
    `NOTIONAL_AT_ENTRY` agrege les notionnels au prix d'entree — c'est une
    photo de l'exposition, pas du risque encouru, lequel depend du stop et
    reste l'affaire du Risk Engine.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of: UtcDatetime
    method: str = Field(min_length=1)
    position_count: int = Field(ge=0)
    exposures: list[CurrencyExposure] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ThemeExposure(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    theme: str = Field(min_length=1)
    currencies: list[CurrencyCode] = Field(default_factory=list)
    net: FiniteDecimal


class ThemeExposureReport(BaseModel):
    """Exposition par theme macro.

    Aucun document metier ne definit de taxonomie de themes : elle est donc
    **configurable** et vide par defaut. Sans configuration, l'outil le dit
    (`THEME_TAXONOMY_NOT_CONFIGURED`) au lieu d'inventer un decoupage.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of: UtcDatetime
    themes: list[ThemeExposure] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class PositionRelation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    left_pair: Pair
    left_direction: Direction
    right_pair: Pair
    right_direction: Direction
    shared_currencies: list[CurrencyCode] = Field(default_factory=list)
    relation: ExposureRelation


class CorrelationReport(BaseModel):
    """Proximite entre positions ouvertes.

    Le MVP agrege l'exposition par devise (sheet section 28) ; ce n'est
    **pas** une matrice de correlation statistique, et `method` le declare.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of: UtcDatetime
    method: str = Field(min_length=1)
    relations: list[PositionRelation] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class RealizedPnlReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of: UtcDatetime
    closed_positions: int = Field(ge=0)
    #: Un total par devise de compte : additionner des devises differentes
    #: exigerait un taux de change que le systeme ne detient pas.
    by_currency: list[Money] = Field(default_factory=list)


class UnrealizedPosition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    position_id: str = Field(min_length=1)
    pair: Pair
    direction: Direction
    quantity: FiniteDecimal
    entry: Price
    mark: Price
    mark_time: UtcDatetime
    #: Exprime en devise de cotation de la paire : sans taux de change, une
    #: conversion vers la devise de compte serait une invention.
    pnl_quote_currency: CurrencyCode
    pnl: FiniteDecimal


class UnrealizedPnlReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of: UtcDatetime
    positions: list[UnrealizedPosition] = Field(default_factory=list)
    #: Renseigne uniquement si toutes les positions partagent la meme devise
    #: de cotation ; sinon `None` + avertissement.
    total: Money | None = None
    warnings: list[str] = Field(default_factory=list)


class PortfolioSnapshot(BaseModel):
    """Vue agregee : etat journalier, positions, ordres, exposition."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of: UtcDatetime
    daily_state: RiskState
    open_positions: list[Position] = Field(default_factory=list)
    active_orders: list[Order] = Field(default_factory=list)
    exposure: ExposureReport
    correlations: CorrelationReport
    unrealized: UnrealizedPnlReport
    realized: RealizedPnlReport


def zero() -> Decimal:
    """Zero decimal, pour eviter un float implicite dans les agregations."""
    return Decimal(0)
