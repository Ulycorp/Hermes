"""Placement du stop intraday (plan section 9.11).

    buffer = max(k x ATR(H1),
                 distance necessaire au-dela du pool de liquidite)

Les deux termes disent la meme chose de deux facons : le stop doit etre hors
de portee du bruit *et* hors de portee de la chasse aux stops. Prendre le
maximum, jamais la moyenne : une moyenne accepterait d'etre a l'interieur de
l'une des deux zones dangereuses.

Regle qui prime sur la formule : **le stop reste derriere l'invalidation
reelle**. Le buffer s'ajoute a l'invalidation, il ne la remplace pas et ne la
rapproche jamais de l'entree — rapprocher le stop pour sauver un R/R
reviendrait a truquer la mesure du risque (sheet section 58, RISK-021).
"""

from collections.abc import Sequence
from decimal import Decimal

from domain.enums import Direction
from domain.models import Price
from domain.models.intraday import LiquidityPool
from engines.intraday.config import IntradayEngineConfig


def stop_buffer(
    *,
    atr: Decimal,
    liquidity_pool_distance: Decimal | None,
    config: IntradayEngineConfig,
) -> Decimal:
    """Marge a ajouter derriere l'invalidation, en unites de cotation.

    Args:
        atr: ATR de reference (H1). Doit etre strictement positif : un ATR
            nul ou negatif est une serie corrompue, pas une volatilite nulle.
        liquidity_pool_distance: distance entre l'invalidation et le pool a
            depasser. `None` quand aucun pool n'a ete identifie : la formule
            se reduit alors a `k x ATR`, et l'appelant sait que le second
            terme n'a pas ete evalue.

    Raises:
        ValueError: ATR invalide, ou distance de pool negative.
    """
    if atr <= 0:
        msg = f"ATR invalide pour le buffer de stop : {atr}"
        raise ValueError(msg)
    volatility_term = config.atr_stop_buffer_k * atr
    if liquidity_pool_distance is None:
        return volatility_term
    if liquidity_pool_distance < 0:
        msg = f"distance de pool negative : {liquidity_pool_distance}"
        raise ValueError(msg)
    pool_term = liquidity_pool_distance + config.liquidity_pool_buffer_atr * atr
    return max(volatility_term, pool_term)


def place_stop(*, invalidation: Price, direction: Direction, buffer: Decimal) -> Price:
    """Stop pose derriere l'invalidation, du cote oppose au trade.

    Raises:
        ValueError: buffer negatif, ou stop resultant negatif ou nul (la
            geometrie proposee n'a pas de sens sur cette paire).
    """
    if buffer < 0:
        msg = f"buffer de stop negatif : {buffer}"
        raise ValueError(msg)
    value = (
        invalidation.value - buffer if direction is Direction.LONG else invalidation.value + buffer
    )
    if value <= 0:
        msg = f"stop invalide : {value} pour une invalidation a {invalidation.value}"
        raise ValueError(msg)
    return Price(value)


def pool_beyond(
    pools: Sequence[LiquidityPool],
    *,
    invalidation: Price,
    direction: Direction,
    atr: Decimal,
    config: IntradayEngineConfig,
) -> LiquidityPool | None:
    """Poche de liquidite la plus lointaine a franchir derriere l'invalidation.

    Seuls les pools situes du cote du stop et a portee de tolerance comptent :
    un pool a dix ATR derriere l'invalidation n'est pas ce qui chasse le stop,
    c'est un autre niveau de la carte.
    """
    if atr <= 0:
        msg = f"ATR invalide pour la recherche de pool : {atr}"
        raise ValueError(msg)
    reach = config.liquidity_pool_tolerance_atr * atr
    if direction is Direction.LONG:
        candidates = [
            pool
            for pool in pools
            if pool.price.value <= invalidation.value
            and invalidation.value - pool.price.value <= reach
        ]
        return min(candidates, key=lambda pool: pool.price.value) if candidates else None
    candidates = [
        pool
        for pool in pools
        if pool.price.value >= invalidation.value and pool.price.value - invalidation.value <= reach
    ]
    return max(candidates, key=lambda pool: pool.price.value) if candidates else None


def stop_for(
    *,
    invalidation: Price,
    direction: Direction,
    atr: Decimal,
    pools: Sequence[LiquidityPool] = (),
    config: IntradayEngineConfig,
) -> Price:
    """Stop complet : invalidation + buffer, poche de liquidite comprise."""
    pool = pool_beyond(
        pools, invalidation=invalidation, direction=direction, atr=atr, config=config
    )
    distance = None if pool is None else abs(invalidation.value - pool.price.value)
    buffer = stop_buffer(atr=atr, liquidity_pool_distance=distance, config=config)
    return place_stop(invalidation=invalidation, direction=direction, buffer=buffer)


__all__ = [
    "place_stop",
    "pool_beyond",
    "stop_buffer",
    "stop_for",
]
