"""Portfolio Engine : agregation deterministe de l'exposition.

Comme les autres moteurs : aucun LLM, aucune horloge murale, aucun etat.
Memes positions = meme agregation.
"""

from engines.portfolio.excursion import (
    proximity,
    r_multiple,
    signed_move,
    unrealized_pnl,
    update_excursion,
)
from engines.portfolio.exposure import (
    ExposureLeg,
    ExposureRelation,
    NotionalLeg,
    gross_currency_exposure,
    leg_exposure,
    net_currency_exposure,
    notional_exposure,
    notional_leg_exposure,
    relation_between,
    shared_currencies,
)
from engines.portfolio.versions import (
    ALGORITHM_VERSIONS,
    PORTFOLIO_ENGINE_VERSION,
    algorithm_version,
)

__all__ = [
    "ALGORITHM_VERSIONS",
    "PORTFOLIO_ENGINE_VERSION",
    "ExposureLeg",
    "ExposureRelation",
    "NotionalLeg",
    "algorithm_version",
    "gross_currency_exposure",
    "leg_exposure",
    "net_currency_exposure",
    "notional_exposure",
    "notional_leg_exposure",
    "proximity",
    "r_multiple",
    "relation_between",
    "shared_currencies",
    "signed_move",
    "unrealized_pnl",
    "update_excursion",
]
