"""Contrats de donnees macroeconomiques (MASTER section 8.2).

    « Les reponses doivent inclure source / published_at / effective_at /
      retrieved_at / revision, afin de permettre le backtest point-in-time. »

C'est l'invariant 10 du systeme (point-in-time, aucun look-ahead) applique
aux donnees macro : un backtest doit voir la donnee **telle qu'elle etait
connue** a l'instant simule, revisions comprises.

Ces modeles sont des **contrats**, pas des donnees : aucune source macro
n'est branchee dans le systeme, et le plan n'en programme aucune avant la
phase agentique. `infrastructure/macro_data/` fournit le protocole et un
fournisseur qui refuse explicitement — jamais de valeur inventee, qu'un LLM
ne saurait distinguer d'une donnee reelle.

La forme d'`EconomicRelease` suit celle de la strategie fondamentale
section 10 (indicator, actual, consensus, previous, revision,
surprise_zscore, importance).
"""

from pydantic import BaseModel, ConfigDict, Field

from domain.models.common import (
    Confidence,
    CurrencyCode,
    FiniteDecimal,
    UtcDatetime,
)


class DataProvenance(BaseModel):
    """Enveloppe point-in-time obligatoire de toute donnee macro."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: Fournisseur d'origine, jamais un intermediaire de cache.
    source: str = Field(min_length=1)
    #: Instant de publication par la source.
    published_at: UtcDatetime
    #: Instant auquel la donnee s'applique (periode de reference).
    effective_at: UtcDatetime
    #: Instant de recuperation par le systeme.
    retrieved_at: UtcDatetime
    #: 0 = publication initiale ; incremente a chaque revision.
    revision: int = Field(default=0, ge=0)


class EconomicRelease(BaseModel):
    """Publication economique et son ecart au consensus.

    `surprise` et `surprise_zscore` sont **calcules** (strategie fondamentale
    section 10 : normalisation par l'ecart-type historique des surprises de
    cet indicateur). Ils restent optionnels : sans historique, la valeur
    honnete est `None`, jamais une approximation.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    release_id: str = Field(min_length=1)
    indicator: str = Field(min_length=1)
    currency: CurrencyCode
    country: str | None = None
    scheduled_at: UtcDatetime
    #: Importance de l'indicateur, 0 a 1 (strategie fondamentale section 10).
    importance: Confidence = 0.0
    unit: str | None = None
    actual: FiniteDecimal | None = None
    consensus: FiniteDecimal | None = None
    previous: FiniteDecimal | None = None
    #: Revision de la valeur precedente publiee avec celle-ci.
    previous_revision: FiniteDecimal | None = None
    surprise: FiniteDecimal | None = None
    surprise_zscore: FiniteDecimal | None = None
    provenance: DataProvenance


class MacroSeriesPoint(BaseModel):
    """Point d'une serie macro (inflation, chomage, PMI...)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    series_id: str = Field(min_length=1)
    currency: CurrencyCode
    observed_at: UtcDatetime
    value: FiniteDecimal
    unit: str | None = None
    provenance: DataProvenance


class RateObservation(BaseModel):
    """Point de courbe de taux ou d'OIS.

    Sert au controle croise de la strategie fondamentale : si la reaction du
    marche de taux contredit la lecture, c'est un signal d'erreur
    d'interpretation.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    currency: CurrencyCode
    #: Nature de la courbe : OIS, GOVERNMENT_YIELD, SWAP...
    curve: str = Field(min_length=1)
    #: Maturite normalisee : 3M, 2Y, 10Y...
    tenor: str = Field(min_length=1)
    value_pct: FiniteDecimal
    observed_at: UtcDatetime
    provenance: DataProvenance


class CentralBankData(BaseModel):
    """Etat de politique monetaire d'une banque centrale."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bank: str = Field(min_length=1)
    currency: CurrencyCode
    policy_rate_pct: FiniteDecimal | None = None
    #: Formulation libre de la source (hawkish, dovish, neutral...) : aucune
    #: taxonomie n'est imposee par les documents metier.
    stance: str | None = None
    next_meeting_at: UtcDatetime | None = None
    provenance: DataProvenance


__all__ = [
    "CentralBankData",
    "DataProvenance",
    "EconomicRelease",
    "MacroSeriesPoint",
    "RateObservation",
]
