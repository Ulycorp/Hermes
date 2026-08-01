"""Metriques pures : extension de prix et ratio rendement/risque.

- Extension (PLAN section 31) : distance signee a une reference, normalisee
  par l'ATR. Metrique brute, jamais convertie en decision metier ici.
- R/R (strategie technique section 16) : le Technical Engine le calcule pour
  l'analyse ; le Risk Engine le **recalculera lui-meme** en phase 4 et ne
  fera jamais confiance a une valeur transmise (PLAN section 51).
"""

from decimal import Decimal


def price_extension_ratio(price: Decimal, reference: Decimal, atr_value: Decimal) -> Decimal:
    """(price - reference) / ATR — positif si le prix est au-dessus de la reference."""
    if atr_value <= 0:
        msg = f"ATR invalide pour l'extension : {atr_value}"
        raise ValueError(msg)
    return (price - reference) / atr_value


def reward_risk_ratio(entry: Decimal, stop: Decimal, target: Decimal) -> Decimal:
    """R/R = |target - entry| / |entry - stop|.

    Exige un scenario coherent : stop et target de part et d'autre de
    l'entree (long : stop < entry < target ; short : target < entry < stop).
    """
    if stop == entry:
        msg = "R/R impossible : stop egal a l'entree"
        raise ValueError(msg)
    if target == entry:
        msg = "R/R impossible : target egal a l'entree"
        raise ValueError(msg)
    long_setup = stop < entry < target
    short_setup = target < entry < stop
    if not (long_setup or short_setup):
        msg = (
            "R/R impossible : stop et target doivent encadrer l'entree "
            f"(entry={entry}, stop={stop}, target={target})"
        )
        raise ValueError(msg)
    return abs(target - entry) / abs(entry - stop)
