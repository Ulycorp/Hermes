"""Confirmation Engine (PLAN section 29, strategie technique section 13).

Une figure ne declenche jamais un trade immediatement : la bougie **suivante
et cloturee** doit la confirmer. Regles evaluees (exemple haussier) :

- clôture dans le bon sens (close > open) ;
- maintien de la zone si une zone d'entree est fournie (close >= zone.low) ;
- eventuel depassement de l'extreme de la figure (optionnel par config) ;
- absence d'invalidation : une clôture au-dela de l'enveloppe de la figure,
  a contre-sens, detruit le pattern.

Verdicts :
- CONFIRMED   : tous les controles requis passent ;
- REJECTED    : le pattern est detruit (invalidation ou zone perdue) ;
- UNCONFIRMED : ni confirme ni detruit -> le setup reste en WAIT.

Le parametre `zone` est un simple intervalle de prix : le Zone Engine
(phase 3) fournira les zones reelles.
"""

from domain.enums import ConfirmationStatus, PatternDirection
from domain.models import Candle, ConfirmationAssessment, PatternMatch, PriceInterval
from engines.technical.versions import algorithm_version

_VERSION = algorithm_version("confirmation")


def evaluate_confirmation(
    pattern: PatternMatch,
    confirmation_candle: Candle,
    *,
    zone: PriceInterval | None = None,
    require_break_of_signal_extreme: bool = False,
) -> ConfirmationAssessment:
    """Evalue la bougie de confirmation d'une figure.

    Raises:
        ValueError: bougie non cloturee ou anterieure a la figure. Ce sont des
            erreurs d'appel (violation du principe « bougies cloturees
            uniquement », PLAN section 24), pas des verdicts.
    """
    if not confirmation_candle.is_closed:
        msg = "confirmation impossible : la bougie n'est pas cloturee"
        raise ValueError(msg)
    if confirmation_candle.open_time < pattern.signal_close_time:
        msg = (
            "confirmation impossible : la bougie precede la fin de la figure "
            f"({confirmation_candle.open_time} < {pattern.signal_close_time})"
        )
        raise ValueError(msg)

    close = confirmation_candle.close.value
    bullish = pattern.direction is PatternDirection.BULLISH

    closed_in_direction = (
        confirmation_candle.is_bullish if bullish else confirmation_candle.is_bearish
    )
    not_invalidated = (
        close >= pattern.envelope_low.value if bullish else close <= pattern.envelope_high.value
    )
    exceeded_extreme = (
        close > pattern.envelope_high.value if bullish else close < pattern.envelope_low.value
    )
    held_zone: bool | None = None
    if zone is not None:
        held_zone = close >= zone.low.value if bullish else close <= zone.high.value

    checks: dict[str, bool | None] = {
        "closed_in_direction": closed_in_direction,
        "held_zone": held_zone,
        "exceeded_signal_extreme": exceeded_extreme,
        "not_invalidated": not_invalidated,
    }

    reasons: list[str] = []
    if not not_invalidated:
        reasons.append("PATTERN_INVALIDATED")
        status = ConfirmationStatus.REJECTED
    elif held_zone is False:
        reasons.append("ZONE_LOST")
        status = ConfirmationStatus.REJECTED
    elif not closed_in_direction:
        reasons.append("CLOSE_AGAINST_DIRECTION")
        status = ConfirmationStatus.UNCONFIRMED
    elif require_break_of_signal_extreme and not exceeded_extreme:
        reasons.append("SIGNAL_EXTREME_NOT_EXCEEDED")
        status = ConfirmationStatus.UNCONFIRMED
    else:
        status = ConfirmationStatus.CONFIRMED

    return ConfirmationAssessment(
        status=status,
        checks=checks,
        reasons=reasons,
        algorithm_version=_VERSION,
    )
