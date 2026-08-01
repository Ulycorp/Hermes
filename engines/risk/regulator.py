"""Regulateur statistique de risque (plan §11.6 et §17.1 a §17.3).

    « Ca transforme le kill switch binaire en regulateur progressif. »

Deux paliers, tires du document §17.2 :

    30 trades + borne superieure de l'IC < 0 -> REDUCED       (risque / 2)
    40 trades + borne superieure de l'IC < 0 -> STOPPED_REVIEW (arret + revue)

Trois principes gouvernent ce module.

**Rien ne se conclut sous 30 trades.** Un echantillon court rend `NORMAL`
avec un motif explicite (« echantillon insuffisant »), jamais un verdict. La
difference compte : un systeme qui coupe le risque apres cinq pertes n'est pas
prudent, il est bruyant.

**La significativite se mesure, elle ne se devine pas.** Le critere n'est pas
« l'esperance est negative » mais « la borne **superieure** de l'intervalle de
confiance est negative » : une esperance de -0,1 R dont l'IC va de -0,9 a +0,7
ne prouve rien du tout.

**Le bootstrap est deterministe.** Il tire avec `random.Random(seed)` et une
graine figee en configuration. Un tirage non seede rendrait le meme historique
capable de couper le risque un jour et pas le lendemain — un regulateur qui
n'est pas reproductible n'est pas auditable, et ne peut donc pas justifier une
reduction de taille devant un journal de bord.

Le regulateur ne touche jamais a la strategie : il ne produit qu'un
multiplicateur (§17.7).
"""

import random
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from domain.enums import RegulatorState
from domain.models import RiskRegulatorState, SegmentStatistics
from engines.experience.statistics import max_drawdown_r
from engines.risk.config import RiskEngineConfig
from engines.risk.multipliers import statistical_multiplier
from engines.risk.versions import algorithm_version

#: Lecture volontaire au chargement : un module absent du registre de versions
#: leve `KeyError` a l'import plutot que de produire des verdicts non versionnes.
_VERSION = algorithm_version("regulator")

_SOURCE = "risk-engine"


def bootstrap_confidence_interval(
    samples: Sequence[Decimal],
    *,
    iterations: int,
    confidence: Decimal,
    seed: int,
) -> tuple[Decimal, Decimal] | None:
    """Intervalle de confiance percentile de l'esperance, par bootstrap.

    Rend `(borne basse, borne haute)`, ou `None` sur un echantillon vide : une
    borne calculee sur zero observation serait un chiffre sans referent.

    Les bornes sont les percentiles empiriques des moyennes reechantillonnees
    (methode « percentile », la plus simple des variantes bootstrap ; elle
    suffit ici parce que la decision porte sur le **signe** d'une borne, pas
    sur sa valeur exacte).

    Raises:
        ValueError: `iterations` < 1, ou `confidence` hors de ]0, 1[. Ces deux
            valeurs viennent de la configuration : une erreur y est une erreur
            de deploiement, pas une donnee manquante.
    """
    if iterations < 1:
        msg = f"bootstrap impossible : {iterations} reechantillonnage(s) demande(s)"
        raise ValueError(msg)
    if not Decimal(0) < confidence < Decimal(1):
        msg = f"niveau de confiance invalide : {confidence}, attendu dans ]0, 1["
        raise ValueError(msg)
    if not samples:
        return None

    size = len(samples)
    # Graine explicite : tirage statistique reproductible, aucun usage
    # cryptographique — c'est justement l'inverse qu'on veut ici.
    generator = random.Random(seed)  # noqa: S311 - bootstrap seede
    means: list[Decimal] = []
    for _ in range(iterations):
        total = Decimal(0)
        for _ in range(size):
            total += samples[generator.randrange(size)]
        means.append(total / size)
    means.sort()

    tail = (Decimal(1) - confidence) / 2
    low_index = min(int(tail * iterations), iterations - 1)
    high_index = max(iterations - 1 - low_index, 0)
    return (means[low_index], means[high_index])


def _segment_statistics(
    segment: str, samples: Sequence[Decimal], *, config: RiskEngineConfig
) -> SegmentStatistics:
    """Statistiques d'une fenetre glissante, en R net (§17.1).

    `expectancy_r` et `win_rate` restent `None` sur un echantillon vide :
    une esperance de 0 sur zero trade est un mensonge arithmetique (meme
    regle que `engines/experience/statistics.py`).
    """
    size = len(samples)
    interval = bootstrap_confidence_interval(
        samples,
        iterations=config.regulator_bootstrap_iterations,
        confidence=config.regulator_confidence,
        seed=config.regulator_bootstrap_seed,
    )
    wins = sum(1 for value in samples if value > 0)
    return SegmentStatistics(
        segment=segment,
        sample_size=size,
        expectancy_r=(sum(samples, Decimal(0)) / size) if size else None,
        win_rate=(Decimal(wins) / size) if size else None,
        total_r=sum(samples, Decimal(0)),
        max_drawdown_r=max_drawdown_r(samples),
        confidence_low=interval[0] if interval is not None else None,
        confidence_high=interval[1] if interval is not None else None,
    )


def _window(
    recent_r: Sequence[Decimal], size: int, *, config: RiskEngineConfig
) -> SegmentStatistics | None:
    """Fenetre des `size` derniers trades, ou `None` si elle est incomplete.

    Une fenetre incomplete n'est pas calculee du tout : la rendre partielle
    inviterait a la lire quand meme, et c'est precisement ce que « rien ne se
    conclut sous 30 trades » interdit.
    """
    if len(recent_r) < size:
        return None
    return _segment_statistics(f"rolling_{size}", tuple(recent_r[-size:]), config=config)


def evaluate_regulator(
    recent_r: Sequence[Decimal],
    *,
    trading_date: date,
    at: datetime,
    config: RiskEngineConfig,
) -> RiskRegulatorState:
    """Etat du regulateur au vu des derniers R nets (§11.6, §17.2).

    `recent_r` est la serie des R nets **dans l'ordre chronologique**, du plus
    ancien au plus recent : le drawdown en depend, et une serie inversee
    rendrait un creux inexistant.

    L'ordre de test va du plus severe au plus permissif — l'arret prime sur la
    reduction, sinon une serie de 40 trades franchement negative ne produirait
    qu'une division par deux.
    """
    reduced = _window(recent_r, config.regulator_reduced_sample, config=config)
    stopped = _window(recent_r, config.regulator_stopped_sample, config=config)

    if stopped is not None and stopped.is_significantly_negative:
        state = RegulatorState.STOPPED_REVIEW
        reason = (
            f"esperance significativement negative sur {config.regulator_stopped_sample} "
            f"trades (borne haute {stopped.confidence_high}) : arret et revue [RISK-037]"
        )
    elif reduced is not None and reduced.is_significantly_negative:
        state = RegulatorState.REDUCED
        reason = (
            f"esperance significativement negative sur {config.regulator_reduced_sample} "
            f"trades (borne haute {reduced.confidence_high}) : risque divise par deux "
            "[RISK-036]"
        )
    elif reduced is None:
        state = RegulatorState.NORMAL
        reason = (
            f"echantillon insuffisant : {len(recent_r)} trades sur "
            f"{config.regulator_reduced_sample} requis ; aucune conclusion [RISK-038]"
        )
    else:
        state = RegulatorState.NORMAL
        reason = (
            f"esperance non significativement negative sur {reduced.sample_size} trades "
            f"(borne haute {reduced.confidence_high})"
        )

    return RiskRegulatorState(
        source=_SOURCE,
        trading_date=trading_date,
        state=state,
        multiplier=statistical_multiplier(state),
        sample_30=reduced,
        sample_40=stopped,
        reason=reason,
        evaluated_at=at,
    )


__all__ = ["bootstrap_confidence_interval", "evaluate_regulator"]
