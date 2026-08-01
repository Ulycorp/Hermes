"""Discipline des parametres : test de plateau (plan section 8.10).

Le document impose, pour chaque parametre : valeur initiale, plateau de
robustesse, test N-1/N/N+1, version, journalisation. Et une conclusion :

    Si une performance s'effondre a une variation minime
    -> CURVE_FITTING_WARNING

L'idee est simple et vaut pour tout le depot : un parametre dont la
performance depend d'une valeur exacte n'a pas ete optimise, il a ete
sur-ajuste a l'historique. Un bon parametre est entoure de voisins presque
aussi bons — il vit sur un plateau, pas sur un pic.

Ce module ne juge pas de la qualite absolue d'un parametre ; il ne compare
que sa performance a celle de ses deux voisins immediats. Il ne modifie
aucune configuration : il produit un avertissement destine au journal et a la
revue, jamais un ajustement automatique.

Fonction pure : (mesures, centre, tolerance) -> verdict.
"""

from collections.abc import Mapping
from decimal import Decimal
from typing import Literal

#: Verdict du test de plateau. Deux valeurs seulement : le test s'applique ou
#: n'a pas lieu d'etre (l'appel echoue alors bruyamment).
PlateauVerdict = Literal["STABLE", "CURVE_FITTING_WARNING"]


def check_parameter_plateau(
    results: Mapping[int, Decimal],
    *,
    centre: int,
    tolerance: Decimal,
) -> PlateauVerdict:
    """Compare la performance au centre a celles de N-1 et N+1.

    `results` associe une valeur entiere du parametre a sa performance
    mesuree (esperance, profit factor, ratio — l'unite appartient a
    l'appelant, seule compte la comparabilite). `tolerance` est une **chute
    relative** acceptee, exprimee en fraction de la performance du centre :
    0,20 tolere une degradation de 20 % chez un voisin.

    Rend `CURVE_FITTING_WARNING` des qu'un voisin tombe sous
    `centre - tolerance x |centre|`. Un voisin *meilleur* que le centre
    n'alarme pas ici : cela ne signale pas un sur-ajustement mais un centre
    mal choisi, decision de calibration qui appartient a la revue.

    Raises:
        ValueError: si N-1 ou N+1 manque — un plateau ne se devine pas a
            partir d'un seul point —, si la tolerance sort de [0, 1], ou si la
            performance du centre est nulle (une chute relative a zero n'a
            aucun sens et serait un faux « STABLE »).
    """
    if not (0 <= tolerance <= 1):
        msg = f"tolerance invalide : {tolerance} (fraction attendue dans [0, 1])"
        raise ValueError(msg)

    neighbours = (centre - 1, centre + 1)
    missing = [key for key in (centre, *neighbours) if key not in results]
    if missing:
        msg = f"test de plateau impossible : mesures manquantes pour {missing}"
        raise ValueError(msg)

    reference = results[centre]
    if reference == 0:
        msg = "test de plateau impossible : performance nulle au centre"
        raise ValueError(msg)

    floor = reference - tolerance * abs(reference)
    if any(results[key] < floor for key in neighbours):
        return "CURVE_FITTING_WARNING"
    return "STABLE"
