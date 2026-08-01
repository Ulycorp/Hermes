"""Calibration des probabilites (plan section 6.13).

    « Le Risk Engine ne doit pas utiliser directement une confiance brute non
      calibree. »

    confiance LLM affichee : 0,90
    confiance utilisee pour le sizing : environ 0,65

Deux outils complementaires :

- le **score de Brier** mesure a posteriori si les probabilites annoncees
  valaient quelque chose. Il vaut `None` sur un echantillon vide, jamais zero :
  zero est le score parfait, et l'afficher faute de donnees serait exactement
  le mensonge inverse de la realite ;
- la **compression de confiance** corrige a priori le bais connu des LLM, qui
  annoncent 0,90 la ou la frequence observee tourne autour de 0,65. Le
  retrecissement se fait vers une probabilite de reference, la methode standard
  quand l'echantillon de calibration est encore trop court pour ajuster une
  courbe — c'est le cas ici, la validation etant forward uniquement.

La compression ne peut **jamais augmenter** une confiance. Un modele peu sur de
lui ne doit pas ressortir plus sur de lui du calibrateur : ce serait creer de
la conviction a partir de rien.
"""

from collections.abc import Sequence
from decimal import Decimal

from engines.fundamental.config import DEFAULT_FUNDAMENTAL_CONFIG, FundamentalEngineConfig

#: Arrondi des confiances calibrees. Fixe pour que deux executions du meme
#: rapport produisent la meme valeur au bit pres dans les journaux.
_CONFIDENCE_DIGITS = 4

_ZERO = Decimal(0)
_ONE = Decimal(1)


def brier_score(
    predictions: Sequence[Decimal],
    outcomes: Sequence[bool],
) -> Decimal | None:
    """Score de Brier : moyenne des carres des ecarts probabilite/realisation.

    0 est parfait, 1 est le pire possible, 0,25 est le score d'un pronostic
    constant a 0,5. `None` sur un echantillon vide — il n'y a pas de score
    « par defaut » d'un modele qu'on n'a jamais observe.
    """
    if len(predictions) != len(outcomes):
        msg = f"echantillon incoherent : {len(predictions)} previsions, {len(outcomes)} issues"
        raise ValueError(msg)
    if not predictions:
        return None

    total = _ZERO
    for prediction, outcome in zip(predictions, outcomes, strict=True):
        if not _ZERO <= prediction <= _ONE:
            msg = f"probabilite hors [0, 1] : {prediction}"
            raise ValueError(msg)
        error = prediction - (_ONE if outcome else _ZERO)
        total += error * error
    return total / len(predictions)


def compress_confidence(
    raw: float,
    *,
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> float:
    """Confiance utilisable pour le sizing, comprimee depuis la confiance brute.

    Avec les valeurs par defaut, l'exemple du document se retrouve exactement :
    0,50 + (0,90 - 0,50) x 0,375 = 0,65, puis plafonnement a 0,75.

    En dessous de la reference, le retrecissement remonterait la confiance vers
    0,5 ; la valeur brute est alors conservee. C'est le seul cas ou le
    calibrateur ne fait rien, et c'est volontaire : il est la pour retirer de la
    conviction, pas pour en distribuer.
    """
    if not 0.0 <= raw <= 1.0:
        msg = f"confiance hors [0, 1] : {raw}"
        raise ValueError(msg)
    shrunk = config.confidence_prior + (raw - config.confidence_prior) * config.confidence_shrink
    return round(min(shrunk, raw, config.max_calibrated_confidence), _CONFIDENCE_DIGITS)


def calibration_gap(
    raw: float,
    *,
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> float:
    """Conviction retiree par la calibration, pour la revue hebdomadaire.

    Suivre cet ecart dans le temps est ce qui permettra un jour de remplacer le
    retrecissement fixe par une courbe ajustee sur l'historique reel — la
    validation forward de la section 6.13.
    """
    return round(raw - compress_confidence(raw, config=config), _CONFIDENCE_DIGITS)


__all__ = [
    "brier_score",
    "calibration_gap",
    "compress_confidence",
]
