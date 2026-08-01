"""Contrats d'entree/sortie du Macro Data MCP (MASTER section 8.2).

Chaque requete porte une barriere `as_of` : sans elle, un backtest verrait
la donnee revisee au lieu du millesime connu a l'instant simule
(invariant 10).
"""

from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import EventTier
from domain.models import (
    CurrencyCode,
    DataProvenance,
    EconomicRelease,
    FiniteDecimal,
    MacroSeriesPoint,
    RateObservation,
    UtcDatetime,
)

_FROZEN = ConfigDict(extra="forbid", frozen=True)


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


# ---------------------------------------------------------------------------
# Taux et calendrier du day trading (plan section 15.7)
#
# Quatre contrats ecrits d'avance, pour quatre outils qui refusent aujourd'hui.
# Les ecrire maintenant a un but precis : le jour ou une source de taux sera
# choisie (backlog P6-005), elle se branchera derriere ces schemas sans que les
# agents, leurs prompts ou leurs skills changent d'une ligne. Aucun de ces
# modeles ne porte de valeur par defaut : un champ absent reste absent.
# ---------------------------------------------------------------------------


class TwoYearYieldQuery(BaseModel):
    model_config = _FROZEN

    currency: CurrencyCode
    #: Fenetre sur laquelle le deplacement est mesure.
    lookback_hours: int = Field(default=24, ge=1, le=720)
    as_of: UtcDatetime | None = None


class TwoYearYield(BaseModel):
    """Rendement souverain 2 ans d'une devise (strategie fondamentale).

    Le 2 ans est le point de courbe qui porte les anticipations de politique
    monetaire : c'est lui que la strategie interroge pour savoir si le marche
    obligataire confirme ou contredit la lecture du prix. `change_bp` reste
    `None` quand la fenetre ne contient pas deux observations — un deplacement
    de zero point de base affirmerait une stabilite que personne n'a mesuree.
    """

    model_config = _FROZEN

    currency: CurrencyCode
    as_of: UtcDatetime
    yield_pct: FiniteDecimal
    change_bp: FiniteDecimal | None = None
    lookback_hours: int = Field(ge=1)
    provenance: DataProvenance


class RateRepricingQuery(BaseModel):
    model_config = _FROZEN

    #: Vide = toutes les devises suivies.
    currencies: list[CurrencyCode] = Field(default_factory=list)
    lookback_hours: int = Field(default=24, ge=1, le=720)
    as_of: UtcDatetime | None = None


class RateRepricingMove(BaseModel):
    """Deplacement d'un point de courbe sur la fenetre demandee."""

    model_config = _FROZEN

    currency: CurrencyCode
    #: Tenor observe (`2Y`, `10Y`, `OIS_1Y`...), tel que la source le nomme.
    tenor: str = Field(min_length=1)
    change_bp: FiniteDecimal
    level_pct: FiniteDecimal | None = None
    provenance: DataProvenance


class RateRepricing(BaseModel):
    """Repricing compare des courbes, entree du brief de 07h00.

    L'ecart de repricing entre deux devises est ce qui donne son sens a un
    score relatif : `PairScore(A/B) = Score(A) - Score(B)`. Rendre les
    deplacements bruts, devise par devise, laisse la soustraction a la couche
    qui connait la paire.
    """

    model_config = _FROZEN

    as_of: UtcDatetime
    lookback_hours: int = Field(ge=1)
    moves: list[RateRepricingMove] = Field(default_factory=list)


class PolicyPricingQuery(BaseModel):
    model_config = _FROZEN

    currency: CurrencyCode
    horizon_months: int = Field(default=12, ge=1, le=36)
    as_of: UtcDatetime | None = None


class PolicyMeetingPricing(BaseModel):
    """Ce que le marche price pour une reunion donnee."""

    model_config = _FROZEN

    meeting_date: date
    implied_rate_pct: FiniteDecimal
    #: Variation cumulee pricee a cette echeance, en points de base.
    priced_change_bp: FiniteDecimal
    #: Probabilites implicites ; `None` quand la source ne les publie pas.
    hike_probability: FiniteDecimal | None = Field(default=None, ge=0, le=1)
    cut_probability: FiniteDecimal | None = Field(default=None, ge=0, le=1)


class PolicyPricing(BaseModel):
    """Trajectoire de politique monetaire pricee par le marche.

    « Demander ce qui n'etait pas deja price » suppose de savoir ce qui l'est :
    c'est l'objet de cet outil. Il decrit un etat de marche, il ne juge ni la
    trajectoire ni sa credibilite.
    """

    model_config = _FROZEN

    currency: CurrencyCode
    as_of: UtcDatetime
    horizon_months: int = Field(ge=1)
    current_rate_pct: FiniteDecimal | None = None
    meetings: list[PolicyMeetingPricing] = Field(default_factory=list)
    provenance: DataProvenance


class EventCalendarQuery(BaseModel):
    model_config = _FROZEN

    start: UtcDatetime
    end: UtcDatetime
    #: Vide = toutes les devises suivies.
    currencies: list[CurrencyCode] = Field(default_factory=list)
    #: Vide = tous les tiers, y compris ceux qui ne declenchent aucun silence.
    tiers: list[EventTier] = Field(default_factory=list)
    as_of: UtcDatetime | None = None


class CalendarEvent(BaseModel):
    """Publication datee, dans la forme exacte qu'attend le blackout.

    Les quatre champs `event_id`, `currency`, `category` et `tier` sont ceux de
    `engines.calendar.ScheduledEvent` : la politique de silence se lit sur la
    categorie et le tier, la paire concernee sur la devise. Un evenement rendu
    ici alimente donc directement `evaluate_session_gate` sans traduction
    intermediaire ou une convention pourrait se perdre.

    `scheduled_at_utc` est l'horaire **reel** publie par la source, jamais un
    horaire typique : une publication decalee d'une demi-heure rendrait un
    tableau statique faux au moment exact ou il compte.
    """

    model_config = _FROZEN

    event_id: str = Field(min_length=1)
    currency: CurrencyCode
    #: Cle de politique de blackout (`US_TIER_1`, `ECB`, `FOMC`...).
    category: str = Field(min_length=1)
    tier: EventTier
    scheduled_at_utc: UtcDatetime
    indicator: str | None = None
    provenance: DataProvenance


class EventCalendarWindow(BaseModel):
    model_config = _FROZEN

    start: UtcDatetime
    end: UtcDatetime
    as_of: UtcDatetime
    events: list[CalendarEvent] = Field(default_factory=list)
