"""Regime de range : hard gate (plan d'enrichissement section 8.6).

    Dow neutre + Bollinger Band Width faible -> NO_TRADE

Les deux conditions sont **conjointes**. Un Dow directionnel suffit a lever le
gate, meme si la compression n'a pas pu etre mesuree : la regle du document
n'exige pas de mesurer la largeur de bande pour trader une tendance.

Le point delicat est l'autre cas. Quand Dow est neutre et que le percentile
n'est pas calculable (echantillon trop court), le moteur ne repond pas
« pas de range » : il repond `UNKNOWN` et n'ouvre pas les entrees. Ne pas
pouvoir mesurer une compression ne prouve pas son absence, et « donnees
insuffisantes -> NO_TRADE, jamais une estimation » (TECH-045).

Fonctions pures : aucune horloge, aucun I/O, aucun etat.
"""

from collections.abc import Sequence
from decimal import Decimal

from domain.enums import DowRegime, NoTradeReason
from domain.models.technical import RangeRegimeAssessment, RangeRegimeVerdict
from engines.technical.config import RangeRegimeConfig
from engines.technical.indicators import percentile_rank
from engines.technical.versions import algorithm_version

_VERSION = algorithm_version("regime")

#: Regimes sans direction exploitable. `UNKNOWN` y figure a dessein : un Dow
#: indeterminable ne vaut pas une tendance, il vaut une absence de tendance.
NEUTRAL_DOW_REGIMES: frozenset[DowRegime] = frozenset({DowRegime.RANGE, DowRegime.UNKNOWN})


def bollinger_band_width(
    upper: Sequence[Decimal | None],
    middle: Sequence[Decimal | None],
    lower: Sequence[Decimal | None],
) -> list[Decimal | None]:
    """Largeur relative des bandes : (upper - lower) / middle.

    Meme definition que `BollingerSeries.band_width` — elle est reprise ici
    pour pouvoir recalculer la largeur a partir de bandes deja stockees, sans
    redemander la serie de clotures. Toute divergence entre les deux serait un
    defaut : la largeur d'un snapshot doit etre comparable a celle de son
    historique.

    La sortie est alignee sur l'entree ; `None` la ou une bande manque
    (warmup) ou la ou la bande mediane n'est pas strictement positive — une
    largeur relative n'a alors aucun sens et n'est pas approximee.
    """
    if not len(upper) == len(middle) == len(lower):
        msg = "series upper/middle/lower de longueurs differentes"
        raise ValueError(msg)

    result: list[Decimal | None] = []
    for high, mid, low in zip(upper, middle, lower, strict=True):
        if high is None or mid is None or low is None or mid <= 0:
            result.append(None)
            continue
        result.append((high - low) / mid)
    return result


def band_width_percentile(
    widths: Sequence[Decimal | None],
    *,
    lookback: int,
) -> Decimal | None:
    """Rang percentile de la derniere largeur dans les `lookback` dernieres.

    Retourne `None` — jamais une valeur approchee — lorsque l'historique
    exploitable compte moins de `lookback` observations : un percentile
    calcule sur dix points n'est pas un percentile, c'est une illusion de
    mesure.

    La fenetre se termine sur la valeur courante et ne contient donc aucune
    valeur future, a condition que `widths` soit alignee sur des bougies
    cloturees (c'est ce que garantit `prepare_series` en amont).
    """
    if lookback < 2:
        msg = f"lookback invalide pour un percentile : {lookback}"
        raise ValueError(msg)

    usable = [value for value in widths if value is not None]
    if len(usable) < lookback:
        return None
    window = usable[-lookback:]
    return percentile_rank(window, window[-1])


def assess_range_regime(
    *,
    dow_regime: DowRegime,
    band_width_percentile: Decimal | None,
    config: RangeRegimeConfig,
) -> RangeRegimeAssessment:
    """Applique le hard gate du regime de range.

    Trois issues :

    - `TRADABLE` : Dow directionnel, ou Dow neutre avec des bandes larges ;
    - `RANGE_BLOCKED` : les deux conditions du document sont reunies ;
    - `UNKNOWN` : Dow neutre et compression non mesurable.

    Seul `allows_new_entries` fait foi pour agir. Le moteur ne decide pas du
    trade : il ferme une porte, il n'en ouvre aucune.
    """
    threshold = config.low_band_width_percentile
    dow_is_neutral = dow_regime in NEUTRAL_DOW_REGIMES

    verdict: RangeRegimeVerdict
    reasons: tuple[NoTradeReason, ...] = ()
    warnings: tuple[str, ...] = ()

    if not dow_is_neutral:
        verdict = "TRADABLE"
    elif band_width_percentile is None:
        verdict = "UNKNOWN"
        # Pas de code de refus : inventer un RANGE_REGIME reviendrait a
        # affirmer un range qu'on n'a pas mesure. Le journal enregistre le
        # verdict, pas une raison fabriquee.
        warnings = ("BAND_WIDTH_PERCENTILE_UNAVAILABLE",)
    elif band_width_percentile <= threshold:
        verdict = "RANGE_BLOCKED"
        reasons = (NoTradeReason.RANGE_REGIME,)
    else:
        verdict = "TRADABLE"

    return RangeRegimeAssessment(
        verdict=verdict,
        dow_regime=dow_regime,
        dow_is_neutral=dow_is_neutral,
        band_width_percentile=band_width_percentile,
        threshold_percentile=threshold,
        allows_new_entries=verdict == "TRADABLE",
        reasons=reasons,
        warnings=warnings,
        algorithm_version=_VERSION,
    )
