"""Contrats d'entree/sortie du Macro Data MCP (MASTER section 8.2).

Chaque requete porte une barriere `as_of` : sans elle, un backtest verrait
la donnee revisee au lieu du millesime connu a l'instant simule
(invariant 10).
"""

from pydantic import BaseModel, ConfigDict, Field

from domain.models import (
    CurrencyCode,
    DataProvenance,
    EconomicRelease,
    FiniteDecimal,
    MacroSeriesPoint,
    RateObservation,
    UtcDatetime,
)


class CalendarQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    start: UtcDatetime
    end: UtcDatetime
    #: Filtre optionnel ; vide = toutes les devises suivies.
    currencies: list[CurrencyCode] = Field(default_factory=list)
    as_of: UtcDatetime | None = None


class CalendarWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    start: UtcDatetime
    end: UtcDatetime
    as_of: UtcDatetime
    releases: list[EconomicRelease] = Field(default_factory=list)


class ReleaseQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    release_id: str = Field(min_length=1)
    as_of: UtcDatetime | None = None


#: Les outils champ-a-champ (`get_consensus`, `get_actual`...) partagent la
#: meme entree que `get_release` : ce sont des vues, pas d'autres sources.
ReleaseField = ReleaseQuery


class ReleaseValue(BaseModel):
    """Valeur unitaire extraite d'une publication, avec sa provenance."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    release_id: str = Field(min_length=1)
    indicator: str = Field(min_length=1)
    #: Nom du champ extrait : consensus, previous, actual, previous_revision.
    field: str = Field(min_length=1)
    value: FiniteDecimal | None = None
    unit: str | None = None
    provenance: DataProvenance


class RateQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    currency: CurrencyCode
    #: OIS, GOVERNMENT_YIELD, SWAP...
    curve: str = Field(default="OIS", min_length=1)
    as_of: UtcDatetime | None = None


class RateCurve(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    currency: CurrencyCode
    curve: str = Field(min_length=1)
    as_of: UtcDatetime
    points: list[RateObservation] = Field(default_factory=list)


class CentralBankQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    currency: CurrencyCode
    as_of: UtcDatetime | None = None


class SeriesQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    series_id: str = Field(min_length=1)
    start: UtcDatetime | None = None
    end: UtcDatetime | None = None
    as_of: UtcDatetime | None = None


class SeriesWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    series_id: str = Field(min_length=1)
    as_of: UtcDatetime
    points: list[MacroSeriesPoint] = Field(default_factory=list)
