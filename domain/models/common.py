"""Types de base partages par tous les contrats.

PLAN section 16 : les objets critiques sont des schemas Pydantic, jamais des
dictionnaires libres. La validation est stricte a l'entree comme a la sortie
(MASTER section 29).
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Self
from uuid import UUID, uuid4

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    StringConstraints,
    field_validator,
    model_validator,
)

from domain.clock import ensure_utc, utc_now

#: Version du contrat de schema. Toute rupture incrementera cette valeur
#: (PLAN section 4 : schema_version sur chaque resultat critique).
SCHEMA_VERSION = "1.0.0"

#: Datetime timezone-aware normalise en UTC. Refuse les datetime naifs.
UtcDatetime = Annotated[datetime, AfterValidator(ensure_utc)]

#: Code devise ISO 4217.
CurrencyCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]

#: Version semantique d'une strategie ou d'un algorithme.
SemVer = Annotated[str, StringConstraints(pattern=r"^\d+\.\d+\.\d+$")]

#: Empreinte SHA256 en minuscules (tracabilite des documents metier).
Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]

#: Confiance exprimee entre 0 et 1.
Confidence = Annotated[float, Field(ge=0.0, le=1.0)]

#: Score entier borne, utilise pour les scores de qualite (0-100).
Score = Annotated[int, Field(ge=0, le=100)]

_PairString = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}_[A-Z]{3}$")]
_DECIMAL_INVALID = "valeur decimale non finie refusee"


def _check_finite(value: Decimal) -> Decimal:
    if not value.is_finite():
        raise ValueError(_DECIMAL_INVALID)
    return value


#: Decimal fini. `Decimal` est impose pour tout calcul monetaire sensible
#: (MASTER section 52) : jamais de float.
FiniteDecimal = Annotated[Decimal, AfterValidator(_check_finite)]


class Pair(RootModel[_PairString]):
    """Paire Forex, serialisee comme une chaine `EUR_USD`.

    Accepte en entree `EUR_USD`, `EUR/USD`, `EUR-USD` et la casse minuscule ;
    la forme canonique stockee est toujours `BASE_QUOTE` en majuscules.
    """

    model_config = ConfigDict(frozen=True)

    root: _PairString

    @model_validator(mode="before")
    @classmethod
    def _normalise(cls, value: Any) -> Any:
        if isinstance(value, Pair):
            return value.root
        if isinstance(value, str):
            return value.strip().upper().replace("/", "_").replace("-", "_")
        return value

    @model_validator(mode="after")
    def _reject_identical_currencies(self) -> Self:
        if self.base == self.quote:
            msg = f"paire invalide : base et quote identiques ({self.root})"
            raise ValueError(msg)
        return self

    @classmethod
    def of(cls, base: str, quote: str) -> "Pair":
        return cls(f"{base.upper()}_{quote.upper()}")

    @property
    def base(self) -> str:
        """Devise de base (celle que l'on achete sur un LONG)."""
        return self.root[:3]

    @property
    def quote(self) -> str:
        """Devise de cotation."""
        return self.root[4:]

    @property
    def currencies(self) -> tuple[str, str]:
        return (self.base, self.quote)

    def __str__(self) -> str:
        return self.root


class Price(RootModel[FiniteDecimal]):
    """Prix strictement positif, serialise comme un decimal.

    Le type sous-jacent est `Decimal` et non `float` : sur le Forex une erreur
    d'arrondi au 5e chiffre change la distance au stop, donc la taille de
    position (MASTER section 52).
    """

    model_config = ConfigDict(frozen=True)

    root: FiniteDecimal

    @field_validator("root")
    @classmethod
    def _must_be_positive(cls, value: Decimal) -> Decimal:
        if value <= 0:
            msg = f"prix invalide : doit etre strictement positif ({value})"
            raise ValueError(msg)
        return value

    @property
    def value(self) -> Decimal:
        return self.root

    def distance_to(self, other: "Price") -> Decimal:
        """Distance absolue entre deux prix, en unites de cotation."""
        return abs(self.root - other.root)

    def __str__(self) -> str:
        return str(self.root)


class Money(BaseModel):
    """Montant monetaire. Le montant peut etre negatif (PnL realise)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    amount: FiniteDecimal
    currency: CurrencyCode

    @classmethod
    def of(cls, amount: Decimal | int | str, currency: str) -> "Money":
        return cls(amount=Decimal(amount), currency=currency)

    def _assert_same_currency(self, other: "Money") -> None:
        if self.currency != other.currency:
            msg = f"devises incompatibles : {self.currency} vs {other.currency}"
            raise ValueError(msg)

    def __add__(self, other: "Money") -> "Money":
        self._assert_same_currency(other)
        return Money(amount=self.amount + other.amount, currency=self.currency)

    def __sub__(self, other: "Money") -> "Money":
        self._assert_same_currency(other)
        return Money(amount=self.amount - other.amount, currency=self.currency)

    def __str__(self) -> str:
        return f"{self.amount} {self.currency}"


class StrategyVersionSet(BaseModel):
    """Versions de strategie utilisees par une analyse ou un trade.

    MASTER section 20 : chaque trade doit enregistrer les versions utilisees,
    afin de pouvoir repondre plusieurs mois plus tard a la question
    "quelles regles s'appliquaient a ce trade ?".

    `routine` s'est ajoute avec l'enrichissement day trading : la journee
    logique, les fenetres et le flat obligatoire changent le resultat d'un
    trade autant qu'une regle de risque. Le champ porte un defaut pour que
    les trades anterieurs restent lisibles — ils ont ete pris sans routine.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    fundamental: SemVer
    technical: SemVer
    risk: SemVer
    routine: SemVer = "0.0.0"


class DomainEntity(BaseModel):
    """Base des objets persistes.

    MASTER section 16 : tout objet critique porte id, created_at, updated_at,
    version, source et correlation_id.
    """

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    id: UUID = Field(default_factory=uuid4)
    schema_version: SemVer = SCHEMA_VERSION
    version: int = Field(default=1, ge=1)
    source: str = Field(min_length=1)
    correlation_id: UUID | None = None
    created_at: UtcDatetime = Field(default_factory=utc_now)
    updated_at: UtcDatetime = Field(default_factory=utc_now)
