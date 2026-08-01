"""Statistiques segmentees et metriques de courbe (plan sections 16.4 et 17.4).

    « Calculer separement : Asie, Londres, overlap, paires, setups, jours.
      Une session ou une paire n'est coupee qu'apres un echantillon
      suffisant. » (section 17.4, ROUTINE-033)

Quatre principes, herites de `statistics.py` et durcis ici.

**Rien ne se calcule sur un echantillon vide.** Toutes les fonctions rendent
`None`, jamais zero. Une esperance de 0 sur zero trade est un mensonge
arithmetique, et un Ulcer Index de 0 sur une courbe inexistante ferait passer
l'ignorance pour la perfection.

**Un contexte absent ne se devine pas, il se compte a part.** Les trades dont
la cle de segmentation vaut `None` — ceux d'avant l'enrichissement day
trading — sont rassembles dans un segment `UNKNOWN` explicite. Les jeter
silencieusement fausserait les totaux ; les repartir sur les autres segments
inventerait un contexte.

**La significativite ne se devine pas non plus.** `SegmentStatistics` ne
porte de bornes de confiance que si l'appelant fournit un estimateur
d'intervalle. Sans lui, `confidence_high` reste `None`, donc
`is_significantly_negative` reste faux, donc **aucune coupure ne peut etre
prononcee** : c'est le comportement voulu. L'estimateur est injecte plutot
qu'importe parce que le bootstrap vit dans `engines.risk.regulator`, qui
depend deja de `engines.experience` — l'importer ici fermerait le cycle.

**Une metrique de courbe a besoin d'une horloge, pas d'une pendule.** Les
series prennent des `EquityPoint` horodates : le temps passe sous le
plus-haut est une duree observee, jamais un nombre de points.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from domain.enums import TradeOutcome
from domain.models import SegmentStatistics, TradeFeatures
from domain.models.common import SCHEMA_VERSION, FiniteDecimal, SemVer, UtcDatetime
from engines.experience.statistics import max_drawdown_r

_FROZEN = ConfigDict(extra="forbid", frozen=True)

#: Segment des trades dont la cle est inconnue (contexte non enrichi). Il est
#: nomme pour etre visible, et exclu des coupures pour ne pas etre confondu
#: avec une session ou une paire reelle.
UNKNOWN_SEGMENT: Final = "UNKNOWN"

#: Echantillon minimal avant qu'un segment puisse justifier une coupure
#: (ROUTINE-033). La matrice de regles marque cette valeur `PENDING`, « a
#: definir » : elle est donc **parametrable** partout ou elle sert, et la
#: valeur initiale reprend le premier palier du regulateur statistique
#: (section 17.2, 30 trades) plutot que d'inventer un seuil de plus.
MIN_SEGMENT_SAMPLE: Final = 30

#: Convention `date.weekday()` : 0 = lundi. Le dimanche figure parce que la
#: journee logique du lundi commence le dimanche a 23h00 Paris.
_WEEKDAY_LABELS: Final[tuple[str, ...]] = (
    "MONDAY",
    "TUESDAY",
    "WEDNESDAY",
    "THURSDAY",
    "FRIDAY",
    "SATURDAY",
    "SUNDAY",
)

#: Extrait la cle de segmentation d'un trade ; `None` = contexte inconnu.
SegmentKey = Callable[[TradeFeatures], str | None]

#: Rend `(borne basse, borne haute)` de l'esperance, ou `None` sur echantillon
#: vide. Implemente par `engines.risk.regulator.bootstrap_confidence_interval`.
IntervalEstimator = Callable[[Sequence[Decimal]], tuple[Decimal, Decimal] | None]


class EquityPoint(BaseModel):
    """Un point horodate de la courbe d'equity (plan section 16.4)."""

    model_config = _FROZEN

    schema_version: SemVer = SCHEMA_VERSION
    at: UtcDatetime
    equity: FiniteDecimal


def by_session(trade: TradeFeatures) -> str | None:
    """Cle de session (`ASIA`, `LONDON`, `OVERLAP`, `NEW_YORK`)."""
    return trade.session


def by_pair(trade: TradeFeatures) -> str | None:
    return str(trade.pair)


def by_setup(trade: TradeFeatures) -> str | None:
    return trade.setup_type


def by_weekday(trade: TradeFeatures) -> str | None:
    if trade.day_of_week is None:
        return None
    return _WEEKDAY_LABELS[trade.day_of_week]


def _chronological(trades: Iterable[TradeFeatures]) -> tuple[TradeFeatures, ...]:
    """Ordre de cloture croissant : le drawdown et les fenetres en dependent."""
    return tuple(sorted(trades, key=lambda trade: trade.closed_at))


def segment_statistics(
    segment: str,
    trades: Sequence[TradeFeatures],
    *,
    interval: IntervalEstimator | None = None,
) -> SegmentStatistics:
    """Statistiques d'un segment, en R net.

    Les trades sans R connu sont exclus des moyennes (ils y entreraient a
    zero et tireraient l'esperance vers le neutre) mais restent comptes dans
    `sample_size` : masquer leur existence donnerait un segment plus sur
    qu'il ne l'est.
    """
    decided = [trade for trade in trades if trade.outcome is not TradeOutcome.FLAT]
    wins = [trade for trade in decided if trade.outcome is TradeOutcome.WIN]
    values = [trade.realized_r for trade in _chronological(trades) if trade.realized_r is not None]
    bounds = interval(values) if interval is not None and values else None

    return SegmentStatistics(
        segment=segment,
        sample_size=len(trades),
        expectancy_r=(sum(values, Decimal(0)) / len(values)) if values else None,
        win_rate=(Decimal(len(wins)) / len(decided)) if decided else None,
        total_r=sum(values, Decimal(0)),
        max_drawdown_r=max_drawdown_r(values),
        confidence_low=bounds[0] if bounds is not None else None,
        confidence_high=bounds[1] if bounds is not None else None,
    )


def expectancy_by(
    trades: Sequence[TradeFeatures],
    key: SegmentKey,
    *,
    interval: IntervalEstimator | None = None,
) -> tuple[SegmentStatistics, ...]:
    """Esperance par segment (session, paire, setup, jour de semaine).

    Rend un tuple vide sur un echantillon vide — et non un segment a zero.
    L'ordre est alphabetique, `UNKNOWN` en dernier : deux appels sur les memes
    trades rendent la meme sequence, ce qui rend les diffs de dashboard
    lisibles.
    """
    grouped: dict[str, list[TradeFeatures]] = {}
    for trade in trades:
        grouped.setdefault(key(trade) or UNKNOWN_SEGMENT, []).append(trade)

    ordered = sorted(grouped, key=lambda label: (label == UNKNOWN_SEGMENT, label))
    return tuple(segment_statistics(label, grouped[label], interval=interval) for label in ordered)


def is_cuttable(statistics: SegmentStatistics, *, min_sample: int = MIN_SEGMENT_SAMPLE) -> bool:
    """Le segment justifie-t-il une coupure (ROUTINE-033) ?

    Trois conditions, toutes necessaires : un echantillon suffisant, une
    esperance **significativement** negative (borne haute de l'intervalle sous
    zero, pas seulement une moyenne negative), et un segment nomme. `UNKNOWN`
    n'est jamais coupable : couper « le contexte inconnu » ne desactiverait
    rien de reel.
    """
    return (
        statistics.segment != UNKNOWN_SEGMENT
        and statistics.sample_size >= min_sample
        and statistics.is_significantly_negative
    )


def ulcer_index(equity_curve: Sequence[EquityPoint]) -> Decimal | None:
    """Ulcer Index : moyenne quadratique des creux relatifs, en pourcents.

    Mesure la **profondeur et la duree** de l'inconfort, la ou le drawdown
    maximal ne retient qu'un instant. Rend `None` :

    - sur une courbe vide — aucune conclusion ;
    - si un sommet courant est nul ou negatif — le creux relatif n'y est pas
      defini, et le forcer donnerait un chiffre credible et faux.
    """
    if not equity_curve:
        return None

    ordered = sorted(equity_curve, key=lambda point: point.at)
    peak = ordered[0].equity
    squares: list[Decimal] = []
    for point in ordered:
        peak = max(peak, point.equity)
        if peak <= 0:
            return None
        drawdown_pct = (point.equity - peak) / peak * Decimal(100)
        squares.append(drawdown_pct * drawdown_pct)
    return (sum(squares, Decimal(0)) / len(squares)).sqrt()


def time_under_high(equity_curve: Sequence[EquityPoint]) -> timedelta | None:
    """Temps passe sous le plus-haut de la courbe (plan section 16.4).

    Chaque intervalle est impute a son point de depart : la duree mesuree est
    celle pendant laquelle la courbe **etait** sous son sommet. Le dernier
    point ne fonde aucun intervalle — il n'a pas de suivant, et prolonger
    jusqu'a « maintenant » ferait entrer une horloge murale dans une fonction
    pure.

    Rend `None` sous deux points : une duree exige un intervalle. Rend
    `timedelta(0)` quand la courbe n'a jamais quitte son sommet — la, le zero
    est une observation, pas une absence.
    """
    if len(equity_curve) < 2:
        return None

    ordered = sorted(equity_curve, key=lambda point: point.at)
    peak = ordered[0].equity
    under = timedelta(0)
    for point, following in pairwise(ordered):
        peak = max(peak, point.equity)
        if point.equity < peak:
            under += following.at - point.at
    return under


def rolling_win_rate(trades: Sequence[TradeFeatures], window: int) -> Decimal | None:
    """Win rate des `window` derniers trades clos (plan section 16.4).

    Rend `None` tant que la fenetre n'est pas pleine : une « moyenne glissante
    sur 20 » calculee sur 7 trades n'est pas la meme mesure, et l'afficher
    sous le meme nom induirait en erreur. Rend `None` aussi si la fenetre ne
    contient que des trades `FLAT` — il n'y a alors rien a gagner ni a perdre.

    Raises:
        ValueError: fenetre inferieure a 1. C'est une erreur d'appel, pas une
            donnee manquante.
    """
    if window < 1:
        msg = f"fenetre glissante invalide : {window}, attendu >= 1"
        raise ValueError(msg)
    if len(trades) < window:
        return None

    recent = _chronological(trades)[-window:]
    decided = [trade for trade in recent if trade.outcome is not TradeOutcome.FLAT]
    if not decided:
        return None
    wins = sum(1 for trade in decided if trade.outcome is TradeOutcome.WIN)
    return Decimal(wins) / len(decided)


def quality_score_drift(
    trades: Sequence[TradeFeatures], *, window: int | None = None
) -> Decimal | None:
    """Derive du score de qualite de decision (plan sections 16.4 et 17.5).

    Compare la moyenne des `window` derniers scores a celle des `window`
    precedents. Positif = le processus s'ameliore, independamment des
    resultats — c'est precisement l'interet de la mesure : le score de qualite
    juge la decision, pas le PnL.

    `window` a `None` coupe l'echantillon note en deux moities egales, ce qui
    evite d'inventer une constante pour la revue hebdomadaire.

    Rend `None` quand moins de `2 * window` trades portent un score : les
    trades sans score sont exclus, jamais comptes comme mediocres.

    Raises:
        ValueError: fenetre explicite inferieure a 1.
    """
    if window is not None and window < 1:
        msg = f"fenetre de derive invalide : {window}, attendu >= 1"
        raise ValueError(msg)

    scored = [
        trade.decision_quality
        for trade in _chronological(trades)
        if trade.decision_quality is not None
    ]
    size = window if window is not None else len(scored) // 2
    if size < 1 or len(scored) < 2 * size:
        return None

    recent = scored[-size:]
    previous = scored[-2 * size : -size]
    return (Decimal(sum(recent)) - Decimal(sum(previous))) / size


def first_vs_second_trade(
    trades: Sequence[TradeFeatures],
    *,
    interval: IntervalEstimator | None = None,
) -> tuple[SegmentStatistics, SegmentStatistics]:
    """Premier trade du jour contre second (plan section 16.4).

    La question du document est simple : le second trade de la journee
    vaut-il le premier ? Une reponse negative franche justifierait de ramener
    le plafond quotidien de deux a un — decision de revue hebdomadaire, jamais
    d'un seul echantillon.

    Seuls les trades portant un `trading_day_id` participent : sans journee
    logique, il n'y a pas de rang. Le rang est etabli sur `closed_at`, faute
    d'instant d'entree dans le vecteur — approximation exacte tant qu'un trade
    du jour ne survit pas a un autre, ce que le flat obligatoire garantit
    rarement mais ce que rien ne verifie ici.

    Les trades de rang superieur a deux sont ignores : sheet section 58 en
    plafonne deux par jour, et un troisieme releverait de l'incident, pas de
    la statistique.
    """
    by_day: dict[UUID, list[TradeFeatures]] = {}
    for trade in _chronological(trades):
        if trade.trading_day_id is not None:
            by_day.setdefault(trade.trading_day_id, []).append(trade)

    first = [day_trades[0] for day_trades in by_day.values()]
    second = [day_trades[1] for day_trades in by_day.values() if len(day_trades) > 1]
    return (
        segment_statistics("FIRST_TRADE_OF_DAY", first, interval=interval),
        segment_statistics("SECOND_TRADE_OF_DAY", second, interval=interval),
    )


def m15_confirmation_effect(
    trades: Sequence[TradeFeatures],
    *,
    confirmed: Callable[[TradeFeatures], bool | None],
    interval: IntervalEstimator | None = None,
) -> tuple[SegmentStatistics, SegmentStatistics]:
    """Effet de la bougie de confirmation M15 (plan sections 16.4 et 16.6).

    `confirmed` repond pour chaque trade : `True` (confirmation constatee),
    `False` (entree sans confirmation), `None` (**non su**). Les `None` sont
    exclus des deux segments : les ranger dans « sans confirmation »
    transformerait une lacune de journalisation en preuve contre la regle.

    Le predicat est fourni par l'appelant parce que le vecteur de trade ne
    porte pas la confirmation : elle vit dans le dossier technique fige.
    """
    with_confirmation: list[TradeFeatures] = []
    without: list[TradeFeatures] = []
    for trade in trades:
        verdict = confirmed(trade)
        if verdict is True:
            with_confirmation.append(trade)
        elif verdict is False:
            without.append(trade)

    return (
        segment_statistics("WITH_M15_CONFIRMATION", with_confirmation, interval=interval),
        segment_statistics("WITHOUT_M15_CONFIRMATION", without, interval=interval),
    )


def segment_index(statistics: Sequence[SegmentStatistics]) -> Mapping[str, SegmentStatistics]:
    """Index par nom de segment, pour les vues de supervision."""
    return {item.segment: item for item in statistics}


__all__ = [
    "MIN_SEGMENT_SAMPLE",
    "UNKNOWN_SEGMENT",
    "EquityPoint",
    "IntervalEstimator",
    "SegmentKey",
    "by_pair",
    "by_session",
    "by_setup",
    "by_weekday",
    "expectancy_by",
    "first_vs_second_trade",
    "is_cuttable",
    "m15_confirmation_effect",
    "quality_score_drift",
    "rolling_win_rate",
    "segment_index",
    "segment_statistics",
    "time_under_high",
    "ulcer_index",
]
