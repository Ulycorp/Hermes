"""Ablation et tests A/B, **hors production** (plan sections 16.5 et 16.6).

    « Comparer hors production : entree aleatoire dans la fenetre
      fondamentale vs chaine technique complete. » (section 16.5)

Ce module repond a une seule question, la plus desagreable qui soit : la
chaine technique apporte-t-elle quelque chose, ou le resultat vient-il du
biais fondamental et de l'horaire ? Une comparaison qui conclut « non » vaut
plus qu'une saison de trades gagnants inexpliques.

**Aucune fonction d'ici ne doit influencer une decision en direct.** Ce n'est
pas une recommandation de style : une esperance d'ablation est calculee sur
un bras **synthetique**, dont les trades n'ont jamais existe, sans slippage,
sans refus du Risk Engine et sans le temps qu'il aurait fallu pour les
placer. Les resultats portent donc `usage = "ANALYSIS_ONLY"` jusque dans le
dashboard, et le type litteral empeche de l'elargir.

Le tirage aleatoire est **seede**, comme le bootstrap du regulateur : une
ablation qui conclut differemment a chaque execution ne conclut rien.

Les deux bras sont fournis par l'appelant (rejeu, simulation) ; ce module ne
simule rien lui-meme. Il n'a pas de prix, donc pas le droit d'imaginer un
resultat de trade.
"""

import random
from collections.abc import Sequence
from decimal import Decimal
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from domain.models import SegmentStatistics, TradeFeatures
from domain.models.common import SCHEMA_VERSION, FiniteDecimal, SemVer
from engines.experience.segments import IntervalEstimator, segment_statistics

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: Marqueur porte par tout resultat d'ablation. Litteral a valeur unique :
#: il n'existe aucune valeur qui autoriserait un usage en production.
AblationUsage = Literal["ANALYSIS_ONLY"]

#: Libelles figes des deux bras de l'ablation (section 16.5).
RANDOM_ENTRY_ARM: Final = "RANDOM_ENTRY_IN_FUNDAMENTAL_WINDOW"
TECHNICAL_CHAIN_ARM: Final = "FULL_TECHNICAL_CHAIN"


class MissedTradeCount(BaseModel):
    """Trades manques sur une periode (plan section 16.6).

    Les deux nombres voyagent ensemble parce qu'un compte de trades manques
    sans nombre d'occasions ne se compare pas : trois manques sur cinq
    occasions et trois sur cinquante ne racontent pas la meme histoire.
    """

    model_config = _FROZEN

    missed: int = Field(ge=0)
    opportunities: int = Field(ge=0)

    @property
    def rate(self) -> Decimal | None:
        """Frequence de trades manques ; `None` sans occasion observee."""
        if self.opportunities == 0:
            return None
        return Decimal(self.missed) / self.opportunities


class ArmComparison(BaseModel):
    """Comparaison de deux bras (plan sections 16.5 et 16.6)."""

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    arm_a: SegmentStatistics
    arm_b: SegmentStatistics
    #: `b - a`. `None` des qu'un des deux bras n'a pas d'esperance calculable.
    expectancy_delta: FiniteDecimal | None = None
    win_rate_delta: FiniteDecimal | None = None
    usage: AblationUsage = "ANALYSIS_ONLY"
    warnings: tuple[str, ...] = ()


class ConfirmationAbResult(BaseModel):
    """A/B avant / apres bougie de confirmation (plan section 16.6).

    Le document demande quatre mesures : win rate, esperance, R/R et
    frequence de trades manques. Les trois premieres vivent dans les
    `SegmentStatistics` des deux bras ; la quatrieme est la seule qui ne se
    lise pas dans les trades — un trade manque n'a laisse aucune trace, il
    faut l'avoir compte au moment ou il a ete refuse.
    """

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    before: SegmentStatistics
    after: SegmentStatistics
    #: R/R **planifie** moyen, tel que le setup l'annoncait.
    avg_planned_rr_before: FiniteDecimal | None = None
    avg_planned_rr_after: FiniteDecimal | None = None
    missed_rate_before: FiniteDecimal | None = None
    missed_rate_after: FiniteDecimal | None = None
    usage: AblationUsage = "ANALYSIS_ONLY"
    warnings: tuple[str, ...] = ()


def draw_random_entries[T](pool: Sequence[T], *, count: int, seed: int) -> tuple[T, ...]:
    """Tirage sans remise et **reproductible** dans la fenetre fondamentale.

    Le bras aleatoire de l'ablation se construit ici : parmi toutes les
    entrees possibles de la fenetre ou le fondamental etait favorable, on en
    tire `count` au hasard. C'est le contrefactuel « et si on etait entre
    n'importe quand, sans chaine technique ? ».

    Rend le pool entier quand il est plus petit que `count` — tirer avec
    remise gonflerait artificiellement l'echantillon.

    Raises:
        ValueError: `count` negatif.
    """
    if count < 0:
        msg = f"tirage invalide : {count} entrees demandees"
        raise ValueError(msg)
    if count >= len(pool):
        return tuple(pool)
    # Graine explicite : ablation reproductible, aucun usage cryptographique.
    generator = random.Random(seed)  # noqa: S311 - tirage d'ablation seede
    return tuple(generator.sample(list(pool), count))


def _delta(left: Decimal | None, right: Decimal | None) -> Decimal | None:
    """`right - left`, ou `None` des qu'un des deux termes manque."""
    if left is None or right is None:
        return None
    return right - left


def _mean_planned_rr(trades: Sequence[TradeFeatures]) -> Decimal | None:
    values = [trade.planned_rr for trade in trades if trade.planned_rr is not None]
    if not values:
        return None
    return sum(values, Decimal(0)) / len(values)


def compare_arms(
    arm_a: Sequence[TradeFeatures],
    arm_b: Sequence[TradeFeatures],
    *,
    label_a: str,
    label_b: str,
    interval: IntervalEstimator | None = None,
) -> ArmComparison:
    """Compare deux bras d'experience. Analyse seulement (section 16.5)."""
    statistics_a = segment_statistics(label_a, arm_a, interval=interval)
    statistics_b = segment_statistics(label_b, arm_b, interval=interval)

    warnings: list[str] = []
    if not arm_a or not arm_b:
        warnings.append("EMPTY_ARM: un des deux bras est vide, aucun ecart interpretable")
    if statistics_a.sample_size != statistics_b.sample_size:
        warnings.append(
            f"UNEQUAL_ARMS: {statistics_a.sample_size} contre {statistics_b.sample_size} trades, "
            "l'ecart d'esperance ne se lit pas comme une preuve"
        )

    return ArmComparison(
        arm_a=statistics_a,
        arm_b=statistics_b,
        expectancy_delta=_delta(statistics_a.expectancy_r, statistics_b.expectancy_r),
        win_rate_delta=_delta(statistics_a.win_rate, statistics_b.win_rate),
        warnings=tuple(warnings),
    )


def random_entry_ablation(
    technical_chain: Sequence[TradeFeatures],
    random_entries: Sequence[TradeFeatures],
    *,
    interval: IntervalEstimator | None = None,
) -> ArmComparison:
    """Chaine technique complete contre entree aleatoire (section 16.5).

    `expectancy_delta` se lit « ce que la chaine technique ajoute a une entree
    prise au hasard dans la meme fenetre fondamentale ». Un ecart nul ou
    negatif est un resultat, pas une anomalie a corriger : il dit ou l'edge
    n'est pas.
    """
    return compare_arms(
        random_entries,
        technical_chain,
        label_a=RANDOM_ENTRY_ARM,
        label_b=TECHNICAL_CHAIN_ARM,
        interval=interval,
    )


def confirmation_ab_test(
    before: Sequence[TradeFeatures],
    after: Sequence[TradeFeatures],
    *,
    missed_before: MissedTradeCount | None = None,
    missed_after: MissedTradeCount | None = None,
    interval: IntervalEstimator | None = None,
) -> ConfirmationAbResult:
    """A/B « avant confirmation » contre « apres confirmation » (section 16.6).

    L'arbitrage est connu d'avance et c'est justement ce qu'il faut chiffrer :
    attendre la bougie de confirmation ameliore la qualite des entrees **et**
    fait manquer des mouvements. Sans le compte de trades manques, la
    comparaison est biaisee en faveur de l'attente — c'est pourquoi son
    absence est signalee plutot que comblee par un zero.
    """
    warnings: list[str] = []
    if missed_before is None or missed_after is None:
        warnings.append(
            "MISSED_TRADES_UNKNOWN: frequence de trades manques non comptee, "
            "la comparaison favorise mecaniquement l'attente de confirmation"
        )
    for label, counted in (("before", missed_before), ("after", missed_after)):
        if counted is not None and counted.opportunities == 0:
            warnings.append(f"NO_OPPORTUNITY: aucune occasion observee sur le bras {label}")

    return ConfirmationAbResult(
        before=segment_statistics("BEFORE_CONFIRMATION", before, interval=interval),
        after=segment_statistics("AFTER_CONFIRMATION", after, interval=interval),
        avg_planned_rr_before=_mean_planned_rr(before),
        avg_planned_rr_after=_mean_planned_rr(after),
        missed_rate_before=missed_before.rate if missed_before is not None else None,
        missed_rate_after=missed_after.rate if missed_after is not None else None,
        warnings=tuple(warnings),
    )


__all__ = [
    "RANDOM_ENTRY_ARM",
    "TECHNICAL_CHAIN_ARM",
    "AblationUsage",
    "ArmComparison",
    "ConfirmationAbResult",
    "MissedTradeCount",
    "compare_arms",
    "confirmation_ab_test",
    "draw_random_entries",
    "random_entry_ablation",
]
