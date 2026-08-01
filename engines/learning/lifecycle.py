"""Cycle de vie d'une lecon (PLAN sections 109-115, MASTER section 18).

Machine a etats **stricte** et deterministe : chaque transition a des
conditions verifiables, et aucune ne se franchit sans preuve.

    OBSERVATION  --(assez de preuves)-->        HYPOTHESIS
    HYPOTHESIS   --(hypothese formalisee)-->    UNDER_TEST
    UNDER_TEST   --(backtest + walk-forward + shadow tous passes)--> VALIDATED
    UNDER_TEST   --(une etape echoue)-->        REJECTED

Trois refus structurels, qui sont l'invariant 9 rendu executable :

- **on ne saute jamais une etape** : passer d'`OBSERVATION` a `VALIDATED`
  n'est pas exprimable, la fonction refuse ;
- **`VALIDATED` ne modifie rien** : elle autorise a *proposer* une nouvelle
  version de strategie, qu'un humain approuve (PLAN section 115) ;
- **un seul trade ne prouve rien** : `minimum_sample` est verifie sur les
  preuves de type TRADE, pas sur le nombre total d'observations.
"""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from domain.enums import LessonStatus
from domain.models import Lesson, LessonEvidence, StrategyProposal, ValidationRun

#: Preuves minimales avant de formuler une hypothese. Aucun document ne fixe
#: ce seuil : il est configurable et documente (PLAN section 111).
DEFAULT_MIN_OBSERVATIONS = 5

#: Fenetres favorables exigees en walk-forward (PLAN section 113 : « exiger
#: stabilite sur plusieurs fenetres »).
DEFAULT_MIN_FAVOURABLE_RATIO = Decimal("0.7")

#: Ordre des etapes de validation. Une etape ne se saute pas.
VALIDATION_STAGES: tuple[str, ...] = ("BACKTEST", "WALK_FORWARD", "DEMO_SHADOW")


class TransitionResult(BaseModel):
    """Resultat d'une tentative de transition."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    lesson: Lesson
    changed: bool
    reason: str = Field(min_length=1)


class LearningConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    min_observations: int = Field(default=DEFAULT_MIN_OBSERVATIONS, ge=1)
    min_favourable_ratio: Decimal = Field(default=DEFAULT_MIN_FAVOURABLE_RATIO, gt=0, le=1)


def add_evidence(lesson: Lesson, evidence: LessonEvidence) -> Lesson:
    """Ajoute une preuve sans changer le statut (PLAN section 109).

    « Une observation est enregistree sans changer production. » L'ajout de
    preuve et la transition sont deux gestes distincts, et c'est voulu :
    accumuler ne doit jamais promouvoir automatiquement.
    """
    if any(item.reference_id == evidence.reference_id for item in lesson.evidence):
        return lesson  # idempotent : la meme preuve ne compte qu'une fois
    return lesson.model_copy(update={"evidence": [*lesson.evidence, evidence]})


def update_confidence(lesson: Lesson, *, config: LearningConfig | None = None) -> Lesson:
    """Recalcule la confiance depuis le volume de preuves (PLAN section 110).

    Croissance concave et **bornee a 0,9** tant que la lecon n'est pas
    validee : accumuler des observations ne doit jamais produire une
    certitude, seule la validation le peut.
    """
    settings = config or LearningConfig()
    sample = lesson.sample_size
    if sample == 0:
        return lesson.model_copy(update={"confidence": 0.0})
    ratio = min(1.0, sample / (settings.min_observations * 4))
    ceiling = 1.0 if lesson.status is LessonStatus.VALIDATED else 0.9
    return lesson.model_copy(update={"confidence": round(min(ceiling, ratio), 4)})


def promote_to_hypothesis(
    lesson: Lesson, *, config: LearningConfig | None = None
) -> TransitionResult:
    """`OBSERVATION` -> `HYPOTHESIS` : assez de preuves et une hypothese ecrite."""
    settings = config or LearningConfig()
    if lesson.status is not LessonStatus.OBSERVATION:
        return TransitionResult(
            lesson=lesson, changed=False, reason=f"STATUT_INATTENDU: {lesson.status.value}"
        )
    if lesson.sample_size < settings.min_observations:
        return TransitionResult(
            lesson=lesson,
            changed=False,
            reason=f"PREUVES_INSUFFISANTES: {lesson.sample_size}/{settings.min_observations}",
        )
    if lesson.hypothesis is None:
        return TransitionResult(lesson=lesson, changed=False, reason="HYPOTHESE_ABSENTE")
    return TransitionResult(
        lesson=lesson.model_copy(update={"status": LessonStatus.HYPOTHESIS}),
        changed=True,
        reason="HYPOTHESE_FORMALISEE",
    )


def start_testing(lesson: Lesson) -> TransitionResult:
    """`HYPOTHESIS` -> `UNDER_TEST` : les quatre exigences de PLAN section 111."""
    if lesson.status is not LessonStatus.HYPOTHESIS:
        return TransitionResult(
            lesson=lesson, changed=False, reason=f"STATUT_INATTENDU: {lesson.status.value}"
        )
    hypothesis = lesson.hypothesis
    if hypothesis is None:  # pragma: no cover - garde-fou
        return TransitionResult(lesson=lesson, changed=False, reason="HYPOTHESE_ABSENTE")
    if lesson.sample_size < hypothesis.minimum_sample:
        return TransitionResult(
            lesson=lesson,
            changed=False,
            reason=f"ECHANTILLON_INSUFFISANT: {lesson.sample_size}/{hypothesis.minimum_sample}",
        )
    return TransitionResult(
        lesson=lesson.model_copy(update={"status": LessonStatus.UNDER_TEST}),
        changed=True,
        reason="TEST_DEMARRE",
    )


def record_run(lesson: Lesson, run: ValidationRun) -> Lesson:
    """Enregistre une etape de validation, sans conclure."""
    return lesson.model_copy(update={"runs": [*lesson.runs, run]})


def evaluate_walk_forward(run: ValidationRun, *, config: LearningConfig | None = None) -> bool:
    """Stabilite exigee sur plusieurs fenetres (PLAN section 113)."""
    settings = config or LearningConfig()
    if run.windows <= 1:
        return False  # une seule fenetre n'est pas un walk-forward
    ratio = Decimal(run.favourable_windows) / Decimal(run.windows)
    return ratio >= settings.min_favourable_ratio


def conclude(lesson: Lesson, *, config: LearningConfig | None = None) -> TransitionResult:
    """`UNDER_TEST` -> `VALIDATED` ou `REJECTED` (PLAN sections 112-115).

    Les trois etapes — backtest, walk-forward, shadow — doivent **toutes**
    avoir ete jouees et reussies. Une etape manquante n'est pas une etape
    reussie.
    """
    settings = config or LearningConfig()
    if lesson.status is not LessonStatus.UNDER_TEST:
        return TransitionResult(
            lesson=lesson, changed=False, reason=f"STATUT_INATTENDU: {lesson.status.value}"
        )

    by_stage = {run.stage: run for run in lesson.runs}
    missing = [stage for stage in VALIDATION_STAGES if stage not in by_stage]
    if missing:
        return TransitionResult(
            lesson=lesson, changed=False, reason=f"ETAPES_MANQUANTES: {', '.join(missing)}"
        )

    failures: list[str] = []
    for stage in VALIDATION_STAGES:
        run = by_stage[stage]
        passed = run.passed
        if stage == "WALK_FORWARD":
            passed = passed and evaluate_walk_forward(run, config=settings)
        if not passed:
            failures.append(stage)

    hypothesis = lesson.hypothesis
    if hypothesis is not None:
        effect = by_stage["BACKTEST"].effect
        if effect is None or effect < hypothesis.minimum_effect:
            failures.append("EFFET_INSUFFISANT")

    if failures:
        return TransitionResult(
            lesson=lesson.model_copy(
                update={
                    "status": LessonStatus.REJECTED,
                    "rejection_reason": ", ".join(failures),
                }
            ),
            changed=True,
            reason=f"REJETEE: {', '.join(failures)}",
        )

    validated = lesson.model_copy(update={"status": LessonStatus.VALIDATED})
    return TransitionResult(
        lesson=update_confidence(validated, config=settings),
        changed=True,
        reason="VALIDEE",
    )


def bump_version(version: str) -> str:
    """Increment mineur : `1.2.0` -> `1.3.0` (PLAN section 115)."""
    major, minor, _patch = (int(part) for part in version.split("."))
    return f"{major}.{minor + 1}.0"


def propose_strategy_version(lesson: Lesson, *, current_version: str) -> StrategyProposal | None:
    """Produit la proposition de nouvelle version (PLAN section 115).

    Retourne `None` si la lecon n'est pas validee : c'est le garde-fou de
    l'invariant 9 — aucune proposition ne peut naitre d'une observation.
    La proposition est creee **non approuvee** ; rien n'est applique.
    """
    if lesson.status is not LessonStatus.VALIDATED:
        return None
    backtest = next((run for run in lesson.runs if run.stage == "BACKTEST"), None)
    return StrategyProposal(
        lesson_id=str(lesson.id),
        strategy_area=lesson.strategy_area,
        current_version=current_version,
        proposed_version=bump_version(current_version),
        rationale=lesson.pattern,
        evidence_count=len(lesson.evidence),
        demonstrated_effect=backtest.effect if backtest is not None else None,
        approved=False,
    )


def aggregate(lessons: Sequence[Lesson], *, at: datetime) -> dict[str, int]:
    """Regroupement periodique (PLAN section 110) : compte par motif.

    Simple et deterministe : le regroupement se fait sur le `pattern` exact.
    Un regroupement semantique demanderait des embeddings, que MASTER
    section 47 reserve aux textes et interdit comme base statistique.
    """
    counts: dict[str, int] = {}
    for lesson in lessons:
        counts[lesson.pattern] = counts.get(lesson.pattern, 0) + lesson.sample_size
    return counts


__all__ = [
    "DEFAULT_MIN_FAVOURABLE_RATIO",
    "DEFAULT_MIN_OBSERVATIONS",
    "VALIDATION_STAGES",
    "LearningConfig",
    "TransitionResult",
    "add_evidence",
    "aggregate",
    "bump_version",
    "conclude",
    "evaluate_walk_forward",
    "promote_to_hypothesis",
    "propose_strategy_version",
    "record_run",
    "start_testing",
    "update_confidence",
]
