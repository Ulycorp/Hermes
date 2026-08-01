"""Hierarchie de liquidite (plan section 6.12), hard gate.

    Tier 3 — exotiques -> exclues
    « spreads et gaps incompatibles avec un risk engine serieux »

Le classement est **ferme par defaut** : une paire absente des deux listes est
Tier 3, donc exclue. C'est l'inverse d'un catalogue d'exclusions, et c'est
volontaire — une paire exotique nouvellement disponible chez le broker ne doit
pas devenir tradable simplement parce que personne n'a pense a l'interdire.
"""

from domain.enums import LiquidityTier, NoTradeReason
from domain.models import Pair
from engines.fundamental.config import DEFAULT_FUNDAMENTAL_CONFIG, FundamentalEngineConfig


def tier_of(
    pair: Pair,
    *,
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> LiquidityTier:
    """Tier de liquidite d'une paire ; tout ce qui n'est pas liste est Tier 3."""
    if pair in config.tier1_pairs:
        return LiquidityTier.TIER_1
    if pair in config.tier2_pairs:
        return LiquidityTier.TIER_2
    return LiquidityTier.TIER_3


def is_tradable(
    pair: Pair,
    *,
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> bool:
    """Hard gate : ni un score parfait ni un setup A+ ne rouvrent le Tier 3."""
    return tier_of(pair, config=config).is_tradable


def liquidity_refusal(
    pair: Pair,
    *,
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> NoTradeReason | None:
    """Code de refus journalise pour une paire hors perimetre (section 16.2)."""
    return None if is_tradable(pair, config=config) else NoTradeReason.LIQUIDITY_TIER


def pairs_involving(
    currency: str,
    *,
    config: FundamentalEngineConfig = DEFAULT_FUNDAMENTAL_CONFIG,
) -> tuple[Pair, ...]:
    """Paires tradables exposees a une devise, Tier 1 d'abord.

    Sert au driver du jour : une histoire portant sur une devise ne concerne
    que les paires que le systeme a le droit de travailler.
    """
    normalised = currency.upper()
    return tuple(pair for pair in config.tradable_pairs() if normalised in pair.currencies)


__all__ = [
    "is_tradable",
    "liquidity_refusal",
    "pairs_involving",
    "tier_of",
]
