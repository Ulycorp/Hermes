"""Module petrole : WTI -> CAD (plan section 6.9).

    WTI monte fortement -> soutien potentiel CAD -> pression potentielle sur
    USD/CAD

    « Le WTI ne declenche jamais seul une position. »

Cette derniere phrase est la contrainte de conception du module : rien ici ne
rend une direction d'entree, un score ni un verdict. Le module dit quelle
devise est soutenue et sur quelle paire l'effet se lit, et s'arrete la. Le
declenchement reste au setup technique, et la decision a Hermes.

Le document ne chiffre que la hausse ; la baisse est traitee symetriquement,
ce qui est la lecture naturelle du meme mecanisme (les termes de l'echange du
Canada suivent le brut dans les deux sens). Le choix est documente ici plutot
que suppose dans le code.
"""

from decimal import Decimal

from domain.models import Pair
from domain.models.fundamental import CommodityContext
from engines.fundamental.config import DEFAULT_FUNDAMENTAL_CONFIG, FundamentalEngineConfig

#: Reference de brut suivie en intraday (section 6.9).
OIL_SYMBOL = "WTI"

#: Devise dont les termes de l'echange dependent du brut.
OIL_CURRENCY = "CAD"

#: Paire ou l'effet se lit directement : « le WTI bouge -> USD/CAD bouge dans
#: l'heure » (ameliorations, section I.5.c).
OIL_PAIR = Pair("USD_CAD")


def assess_oil_context(
    change_pct: Decimal | None,
    *,
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> CommodityContext:
    """Contexte petrole a partir de la variation du WTI, en pourcentage.

    `change_pct = None` signifie source indisponible : le contexte est rendu
    vide et porte `SOURCE_UNAVAILABLE`. Il n'est jamais remplace par zero, qui
    affirmerait « le brut n'a pas bouge » — une information que personne n'a
    mesuree.
    """
    if change_pct is None:
        return CommodityContext(
            commodity=OIL_SYMBOL,
            watched_pairs=(OIL_PAIR,),
            evidence=(f"SOURCE_UNAVAILABLE: variation {OIL_SYMBOL} indisponible",),
        )

    significant = abs(change_pct) >= config.oil_significant_move_pct
    if not significant:
        return CommodityContext(
            commodity=OIL_SYMBOL,
            change_pct=change_pct,
            watched_pairs=(OIL_PAIR,),
            evidence=(
                f"{OIL_SYMBOL} {change_pct} % : sous le seuil de "
                f"{config.oil_significant_move_pct} %, aucun effet retenu",
            ),
        )

    rising = change_pct > 0
    direction = "hausse" if rising else "baisse"
    return CommodityContext(
        commodity=OIL_SYMBOL,
        change_pct=change_pct,
        move_is_significant=True,
        supported_currencies=(OIL_CURRENCY,) if rising else (),
        pressured_currencies=() if rising else (OIL_CURRENCY,),
        watched_pairs=(OIL_PAIR,),
        evidence=(
            f"{OIL_SYMBOL} en {direction} de {change_pct} % : "
            f"soutien potentiel {'du' if rising else 'retire au'} {OIL_CURRENCY}",
            f"effet a lire sur {OIL_PAIR}, jamais comme declencheur isole",
        ),
    )


__all__ = [
    "OIL_CURRENCY",
    "OIL_PAIR",
    "OIL_SYMBOL",
    "assess_oil_context",
]
