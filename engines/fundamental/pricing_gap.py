"""Pricing gap : vue Hermes moins pricing marche (plan section 6.6).

    Si l'ecart est inferieur au seuil -> NO_EDGE

C'est le module qui repond a la question de la section 11 de la strategie
fondamentale : « quelle partie de cette information n'etait pas deja connue ou
anticipee ? ». Une inflation elevee n'est pas haussiere si le marche l'attendait
deja ; ce qui se trade est l'ecart, pas le niveau.

Le module ne fabrique rien : il compare deux chiffres qu'on lui donne. Si l'un
des deux manque — pas de courbe OIS, pas de vue chiffree — l'appelant
n'appelle pas et le rapport garde `pricing_gap = None`. Un gap calcule contre
une valeur par defaut serait un edge invente.
"""

from decimal import Decimal

from domain.enums import NoTradeReason
from domain.models.fundamental import PricingGap
from engines.fundamental.config import DEFAULT_FUNDAMENTAL_CONFIG, FundamentalEngineConfig


def evaluate_pricing_gap(
    currency: str,
    hermes_bp: Decimal,
    market_bp: Decimal,
    *,
    threshold_bp: Decimal | None = None,
    horizon: str | None = None,
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> PricingGap:
    """Ecart de trajectoire de taux, en points de base.

    Le signe porte l'information directionnelle : positif, Hermes voit plus de
    resserrement que le marche, ce qui soutient la devise ; negatif, l'inverse.
    L'edge se juge en **valeur absolue** contre le seuil — un marche qui price
    trop de hausses est une opportunite au meme titre qu'un marche qui n'en
    price pas assez.
    """
    threshold = config.pricing_gap_threshold_bp if threshold_bp is None else threshold_bp
    gap = hermes_bp - market_bp
    return PricingGap(
        currency=currency.upper(),
        hermes_view_bp=hermes_bp,
        market_pricing_bp=market_bp,
        gap_bp=gap,
        has_edge=abs(gap) >= threshold,
        threshold_bp=threshold,
        horizon=horizon,
    )


def relative_gap_bp(base: PricingGap, quote: PricingGap) -> Decimal:
    """Ecart de pricing relatif d'une paire : `gap(base) - gap(quote)`.

    Meme logique que le score relatif (fondamentale section 17) : deux devises
    dont le marche sous-price le resserrement de la meme facon ne creent aucune
    divergence exploitable sur leur paire.
    """
    if base.currency == quote.currency:
        msg = f"ecart relatif impossible : deux fois la meme devise ({base.currency})"
        raise ValueError(msg)
    return base.gap_bp - quote.gap_bp


def no_edge_reason(gap: PricingGap) -> NoTradeReason | None:
    """Code de refus journalise quand l'ecart n'atteint pas le seuil.

    `NO_EDGE` est un refus de premiere classe (section 16.2) : une journee sans
    ecart exploitable doit se distinguer d'une journee ou le systeme s'est
    bloque lui-meme.
    """
    return None if gap.has_edge else NoTradeReason.NO_EDGE


__all__ = [
    "evaluate_pricing_gap",
    "no_edge_reason",
    "relative_gap_bp",
]
