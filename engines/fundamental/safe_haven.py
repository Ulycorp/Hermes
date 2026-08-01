"""Module refuge transversal (plan section 6.8).

    RISK_OFF -> JPY et CHF favorises
    RISK_ON  -> AUD, NZD et CAD favorises

    « En risk-off, JPY et CHF se renforcent quelles que soient leurs donnees
      domestiques. »

C'est la raison d'etre du module : en regime de risque, la donnee domestique
cesse d'expliquer la devise. Un moteur qui continuerait a scorer le JPY sur son
inflation se tromperait systematiquement les jours qui comptent.

Le Dollar Smile reste un **sous-module reserve aux paires en dollar** : il
n'est jamais applique a une croix, et il refuse de conclure quand la branche du
sourire n'est pas identifiable. Un dollar peut monter en risk-off (fuite vers
la liquidite) comme en surperformance americaine, et baisser au milieu ; sans
savoir dans quel regime de croissance on se trouve, la reponse honnete est
« aucune conclusion ».
"""

from collections.abc import Sequence

from domain.enums import FundamentalBias, SafeHavenContext
from domain.models import Pair
from domain.models.fundamental import SafeHavenAssessment
from engines.fundamental.config import DEFAULT_FUNDAMENTAL_CONFIG, FundamentalEngineConfig

_USD = "USD"


def assess_safe_haven(
    context: SafeHavenContext,
    *,
    evidence: Sequence[str] = (),
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> SafeHavenAssessment:
    """Devises favorisees et sous pression pour un regime de risque donne.

    `NEUTRAL` et `UNKNOWN` ne favorisent personne, mais pour des raisons
    opposees : le premier est un constat, le second un aveu. Les deux rendent
    des listes vides ; seul `UNKNOWN` ajoute un avertissement, parce qu'il doit
    empecher un lecteur de croire que le regime a ete mesure.
    """
    notes = list(evidence)
    if context is SafeHavenContext.RISK_OFF:
        favoured = config.safe_haven_currencies
        pressured = config.risk_currencies
    elif context is SafeHavenContext.RISK_ON:
        favoured = config.risk_currencies
        pressured = config.safe_haven_currencies
    else:
        favoured = ()
        pressured = ()
        if context is SafeHavenContext.UNKNOWN:
            notes.append("SOURCE_UNAVAILABLE: regime de risque global non mesure")

    return SafeHavenAssessment(
        context=context,
        favoured_currencies=favoured,
        pressured_currencies=pressured,
        evidence=tuple(notes),
    )


def bias_for(currency: str, assessment: SafeHavenAssessment) -> FundamentalBias | None:
    """Effet du regime de risque sur une devise, `None` si le regime est inconnu.

    `NEUTRAL` signifie « le regime ne dit rien sur cette devise » — c'est le cas
    de l'EUR ou du GBP, qui ne sont ni refuges ni devises de risque. `None`
    signifie « le regime lui-meme n'est pas connu », ce qui n'est pas la meme
    chose et ne doit pas se lire comme une absence d'effet.
    """
    if assessment.context is SafeHavenContext.UNKNOWN:
        return None
    normalised = currency.upper()
    if normalised in assessment.favoured_currencies:
        return FundamentalBias.BULLISH
    if normalised in assessment.pressured_currencies:
        return FundamentalBias.BEARISH
    return FundamentalBias.NEUTRAL


def expected_reactions(assessment: SafeHavenAssessment) -> dict[str, FundamentalBias]:
    """Reaction attendue par devise concernee, pour la proposition de driver.

    Ne liste que les devises effectivement concernees : ajouter les autres avec
    un `NEUTRAL` donnerait a la table un air d'exhaustivite qu'elle n'a pas.
    """
    return {
        **dict.fromkeys(assessment.favoured_currencies, FundamentalBias.BULLISH),
        **dict.fromkeys(assessment.pressured_currencies, FundamentalBias.BEARISH),
    }


def dollar_smile_applies(pair: Pair) -> bool:
    """Le Dollar Smile ne concerne que les paires en dollar (section 6.8)."""
    return _USD in pair.currencies


def dollar_smile_bias(
    context: SafeHavenContext,
    *,
    us_growth_outperformance: bool | None = None,
) -> FundamentalBias | None:
    """Branche du Dollar Smile, `None` quand elle n'est pas identifiable.

    Les deux extremites du sourire soutiennent le dollar : la fuite vers la
    liquidite en risk-off, et la surperformance americaine en risk-on. Le creux
    — croissance mondiale synchronisee ou les Etats-Unis ne sont pas en tete —
    lui est defavorable.

    En risk-on sans mesure de la croissance relative americaine, les deux
    lectures restent ouvertes : le module rend `None` plutot que de choisir. En
    regime neutre ou inconnu, il n'y a pas de branche du tout.
    """
    if context is SafeHavenContext.RISK_OFF:
        return FundamentalBias.BULLISH
    if context is SafeHavenContext.RISK_ON and us_growth_outperformance is not None:
        return FundamentalBias.BULLISH if us_growth_outperformance else FundamentalBias.BEARISH
    return None


__all__ = [
    "assess_safe_haven",
    "bias_for",
    "dollar_smile_applies",
    "dollar_smile_bias",
    "expected_reactions",
]
