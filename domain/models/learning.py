"""Validation des apprentissages (PLAN sections 109-115, MASTER section 48).

    « Aucune modification automatique de production. »
    « Une nouvelle strategie produit strategy_version +1. Jamais modification
      silencieuse. » (PLAN section 115)

Le cycle impose par MASTER section 18 est une **machine a etats stricte** :

    OBSERVATION -> HYPOTHESIS -> UNDER_TEST -> VALIDATED / REJECTED

Chaque transition a des conditions verifiables, et aucune ne se franchit
sans preuve. `VALIDATED` ne modifie **rien** : elle produit une proposition
de nouvelle version de strategie, qu'un humain approuve.

C'est l'invariant 9 rendu executable : le systeme apprend, mais il ne se
reecrit jamais lui-meme.
"""

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import LessonStatus, StrategyArea
from domain.models.common import (
    SCHEMA_VERSION,
    Confidence,
    DomainEntity,
    FiniteDecimal,
    SemVer,
    UtcDatetime,
)

_FROZEN = ConfigDict(extra="forbid", frozen=True)


class LessonEvidence(BaseModel):
    """Une preuve rattachee a une lecon : un trade, un backtest, une fenetre."""

    model_config = _FROZEN

    #: TRADE, BACKTEST, WALK_FORWARD, SHADOW.
    kind: str = Field(min_length=1)
    reference_id: str = Field(min_length=1)
    observed_at: UtcDatetime
    #: Effet mesure sur la metrique cible, si quantifiable.
    metric_delta: FiniteDecimal | None = None
    detail: str | None = None


class LessonHypothesis(BaseModel):
    """Hypothese formalisee, exigee pour passer `UNDER_TEST` (PLAN section 111)."""

    model_config = _FROZEN

    statement: str = Field(min_length=10)
    #: Metrique que le changement est cense ameliorer (expectancy_r, win_rate…).
    target_metric: str = Field(min_length=1)
    #: Amelioration minimale a demontrer pour valider.
    minimum_effect: FiniteDecimal
    #: Taille d'echantillon minimale, configurable (PLAN section 111).
    minimum_sample: int = Field(ge=1)
    #: Description du jeu de donnees retenu.
    dataset: str = Field(min_length=1)


class ValidationRun(BaseModel):
    """Resultat d'une etape de validation (backtest, walk-forward, shadow)."""

    model_config = _FROZEN

    #: BACKTEST, WALK_FORWARD, DEMO_SHADOW.
    stage: str = Field(min_length=1)
    at: UtcDatetime
    sample_size: int = Field(ge=0)
    baseline_metric: FiniteDecimal | None = None
    candidate_metric: FiniteDecimal | None = None
    #: Nombre de fenetres testees (walk-forward) et combien sont favorables.
    windows: int = Field(default=1, ge=1)
    favourable_windows: int = Field(default=0, ge=0)
    passed: bool = False
    notes: list[str] = Field(default_factory=list)

    @property
    def effect(self) -> FiniteDecimal | None:
        if self.baseline_metric is None or self.candidate_metric is None:
            return None
        return self.candidate_metric - self.baseline_metric


class Lesson(DomainEntity):
    """Lecon en cours de vie (MASTER section 18).

    `status` ne change jamais tout seul : chaque transition passe par le
    pipeline de validation, qui verifie ses conditions.
    """

    status: LessonStatus = LessonStatus.OBSERVATION
    strategy_area: StrategyArea
    pattern: str = Field(min_length=1)
    hypothesis: LessonHypothesis | None = None
    evidence: list[LessonEvidence] = Field(default_factory=list)
    runs: list[ValidationRun] = Field(default_factory=list)
    confidence: Confidence = 0.0
    #: Renseigne au rejet : pourquoi la lecon n'a pas tenu.
    rejection_reason: str | None = None

    @property
    def sample_size(self) -> int:
        return len([item for item in self.evidence if item.kind == "TRADE"])


class StrategyProposal(BaseModel):
    """Proposition de nouvelle version de strategie (PLAN section 115).

    C'est le **seul** produit d'une lecon validee. Elle n'applique rien : elle
    demande une approbation humaine, et la version cible est explicite.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: SemVer = SCHEMA_VERSION
    lesson_id: str = Field(min_length=1)
    strategy_area: StrategyArea
    current_version: SemVer
    proposed_version: SemVer
    rationale: str = Field(min_length=1)
    evidence_count: int = Field(ge=0)
    #: Effet demontre sur la metrique cible.
    demonstrated_effect: FiniteDecimal | None = None
    #: Toujours False a la creation : aucune application automatique.
    approved: bool = False


__all__ = [
    "Lesson",
    "LessonEvidence",
    "LessonHypothesis",
    "StrategyProposal",
    "ValidationRun",
]
