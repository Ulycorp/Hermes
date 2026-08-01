"""Revue hebdomadaire du vendredi apres flat (plan section 17.5, ROUTINE-032).

    « Apres flat : mise a jour biais de fond, performance session, performance
      paire, performance setup, Brier score, quality drift, incidents,
      lessons. » (section 17.5)

Trois regles gouvernent ce module.

**C'est le seul endroit ou le biais de fond change** (ROUTINE-026). Le veto de
biais ne bouge pas en cours de semaine ; une revue qui l'ajusterait le mardi
ferait du biais un indicateur de plus, alors que c'est un frein de fond.

**Une decision durable est deterministe ou humaine** (section 17.6). Les six
decisions sortent de regles chiffrees — etat du regulateur, incidents,
segments significativement negatifs sur echantillon suffisant. Aucune ne
vient d'un jugement, et `approved_by` reste `None` : la revue **propose**, un
humain valide. Rien ici n'ecrit dans une configuration.

**Sans mesure de significativite, aucune coupure.** Les decisions
`DISABLE_*` exigent un estimateur d'intervalle (le bootstrap seede du
regulateur, injecte par l'appelant). Sans lui, la revue le dit dans ses
incidents plutot que de couper sur une moyenne negative — trois pertes
d'affilee sur une session n'ont jamais prouve qu'elle etait mauvaise.

Le module ne lit aucune horloge : `generated_at` est un parametre, comme
partout ailleurs.
"""

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal

from domain.enums import RegulatorState, WeeklyDecision
from domain.models import RiskRegulatorState, SegmentStatistics, TradeFeatures, WeeklyReview
from engines.experience.segments import (
    MIN_SEGMENT_SAMPLE,
    IntervalEstimator,
    by_pair,
    by_session,
    by_setup,
    by_weekday,
    expectancy_by,
    is_cuttable,
    quality_score_drift,
)

_SOURCE = "experience"


def brier_score(predictions: Sequence[tuple[Decimal, bool]]) -> Decimal | None:
    """Score de Brier des probabilites annoncees (plan sections 16.4 et 17.5).

    Moyenne des carres d'ecart entre la probabilite annoncee et le fait
    observe : 0 = calibration parfaite, 0,25 = valeur d'une piece, 1 = certitude
    systematiquement fausse. C'est la mesure qui distingue « avoir raison » de
    « savoir a quel point on peut avoir tort ».

    Rend `None` sur un echantillon vide — un score de 0 y signifierait
    « parfaitement calibre », soit l'inverse de la verite.

    Raises:
        ValueError: probabilite hors de [0, 1]. Une probabilite invalide est
            une erreur de cablage, pas une donnee manquante.
    """
    if not predictions:
        return None
    total = Decimal(0)
    for probability, observed in predictions:
        if not Decimal(0) <= probability <= Decimal(1):
            msg = f"probabilite invalide : {probability}, attendue dans [0, 1]"
            raise ValueError(msg)
        outcome = Decimal(1) if observed else Decimal(0)
        total += (probability - outcome) ** 2
    return total / len(predictions)


def _decide(
    *,
    regulator: RiskRegulatorState | None,
    incidents: Sequence[str],
    sessions: Sequence[SegmentStatistics],
    pairs: Sequence[SegmentStatistics],
    setups: Sequence[SegmentStatistics],
    min_sample: int,
) -> tuple[WeeklyDecision, ...]:
    """Les six decisions de la section 17.6, par regles chiffrees.

    L'ordre de test va du plus severe au plus permissif, et `KEEP_ACTIVE`
    n'apparait que si rien d'autre ne s'impose : une revue qui rendrait a la
    fois « continuer » et « reduire » ne dirait rien.
    """
    decisions: list[WeeklyDecision] = []

    if regulator is not None:
        if regulator.state is RegulatorState.STOPPED_REVIEW:
            decisions.append(WeeklyDecision.REQUIRE_REVIEW)
        elif regulator.state is RegulatorState.REDUCED:
            decisions.append(WeeklyDecision.REDUCE_RISK)
    if incidents:
        decisions.append(WeeklyDecision.REQUIRE_REVIEW)

    for segments, decision in (
        (sessions, WeeklyDecision.DISABLE_SESSION),
        (pairs, WeeklyDecision.DISABLE_PAIR),
        (setups, WeeklyDecision.DISABLE_SETUP),
    ):
        if any(is_cuttable(item, min_sample=min_sample) for item in segments):
            decisions.append(decision)

    if not decisions:
        decisions.append(WeeklyDecision.KEEP_ACTIVE)

    # Dedoublonnage stable : `REQUIRE_REVIEW` peut venir de deux causes, il ne
    # doit pas apparaitre deux fois dans la trace persistee.
    return tuple(dict.fromkeys(decisions))


def build_weekly_review(
    trades: Sequence[TradeFeatures],
    *,
    week_start: date,
    week_end: date,
    generated_at: datetime,
    background_biases: Mapping[str, str] | None = None,
    predictions: Sequence[tuple[Decimal, bool]] = (),
    incidents: Sequence[str] = (),
    lessons: Sequence[str] = (),
    regulator: RiskRegulatorState | None = None,
    interval: IntervalEstimator | None = None,
    min_sample: int = MIN_SEGMENT_SAMPLE,
) -> WeeklyReview:
    """Revue du vendredi, produite **apres** le flat (section 17.5).

    Args:
        trades: trades clos de la semaine, dans n'importe quel ordre.
        background_biases: biais de fond de la semaine suivante, tels que le
            moteur fondamental les a produits. `None` n'est pas comble : la
            revue le signale comme incident, parce qu'une semaine sans biais
            mis a jour est une semaine ou ROUTINE-026 n'a pas ete honoree.
        predictions: couples (probabilite annoncee, fait observe) pour le
            score de Brier.
        regulator: etat du regulateur statistique ; il pilote `REDUCE_RISK` et
            `REQUIRE_REVIEW`, la revue ne le recalcule pas.
        interval: estimateur d'intervalle de confiance. Sans lui, aucune
            decision `DISABLE_*` ne peut etre prononcee.
        min_sample: echantillon minimal d'un segment coupable (ROUTINE-033).

    La revue est **rendue**, jamais appliquee : elle ne desactive rien, elle
    n'ecrit aucune configuration, et `approved_by` reste `None` tant qu'un
    humain n'a pas valide (section 17.6).
    """
    sessions = expectancy_by(trades, by_session, interval=interval)
    pairs = expectancy_by(trades, by_pair, interval=interval)
    setups = expectancy_by(trades, by_setup, interval=interval)
    weekdays = expectancy_by(trades, by_weekday, interval=interval)

    observed_incidents = list(incidents)
    if background_biases is None:
        observed_incidents.append(
            "BIAIS_DE_FOND_NON_FOURNI: la revue n'a pas recu de biais pour la semaine "
            "suivante (ROUTINE-026)"
        )
    if interval is None:
        observed_incidents.append(
            "SIGNIFICATIVITE_NON_MESUREE: aucun estimateur d'intervalle fourni, "
            "aucune coupure de session, de paire ou de setup n'est prononcable"
        )

    return WeeklyReview(
        source=_SOURCE,
        week_start=week_start,
        week_end=week_end,
        background_biases=dict(background_biases or {}),
        session_statistics=sessions,
        pair_statistics=pairs,
        setup_statistics=setups,
        weekday_statistics=weekdays,
        brier_score=brier_score(predictions),
        quality_score_drift=quality_score_drift(trades),
        incidents=tuple(observed_incidents),
        lessons=tuple(lessons),
        decisions=_decide(
            regulator=regulator,
            incidents=observed_incidents,
            sessions=sessions,
            pairs=pairs,
            setups=setups,
            min_sample=min_sample,
        ),
        approved_by=None,
        generated_at=generated_at,
    )


def cuttable_segments(
    review: WeeklyReview, *, min_sample: int = MIN_SEGMENT_SAMPLE
) -> tuple[str, ...]:
    """Segments qui fondent les decisions `DISABLE_*` de cette revue.

    `WeeklyReview.decisions` dit *quoi* desactiver mais pas *lequel* : le
    contrat persiste des enumerations, pas des cibles. Cette fonction rend les
    noms de segments concernes, pour que la validation humaine porte sur
    quelque chose de nomme.
    """
    return tuple(
        item.segment
        for group in (
            review.session_statistics,
            review.pair_statistics,
            review.setup_statistics,
        )
        for item in group
        if is_cuttable(item, min_sample=min_sample)
    )


__all__ = ["brier_score", "build_weekly_review", "cuttable_segments"]
