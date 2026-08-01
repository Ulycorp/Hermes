"""Niveaux laisses par une publication (plan section 10.6).

Quatre niveaux, et rien d'autre : `post_news_high`, `post_news_low`,
`impulse_origin`, `first_retest_level`.

Le moteur rend `None` plutot qu'un niveau approximatif quand la fenetre
d'observation ne contient pas assez de bougies. Un niveau invente serait pire
qu'un niveau absent : Hermes attendrait un retest a un prix qui n'a jamais eu
de signification, et le refus « pas assez de donnees » ne serait jamais
prononce.
"""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from domain.models import Candle, Pair, Price
from domain.models.postnews import PostNewsLevels
from engines.postnews.config import PostNewsEngineConfig
from engines.postnews.reaction import (
    ENGINE_SOURCE,
    observation_window,
    post_event_candles,
    timeframe_of,
)
from engines.technical import prepare_series


def compute_post_news_levels(
    candles: Sequence[Candle],
    *,
    event_id: str,
    pair: Pair,
    event_at: datetime,
    config: PostNewsEngineConfig,
) -> PostNewsLevels | None:
    """Niveaux post-news, `None` si la fenetre n'est pas assez fournie.

    `impulse_origin` est le dernier prix cloture **avant** la publication ; a
    defaut de bougie anterieure, l'ouverture de la premiere bougie posterieure
    fait office d'origine. Ce repli reste un prix observe, jamais une
    interpolation — mais il perd le contexte d'avant evenement, ce que la
    lecture de la reaction signale de son cote en qualite degradee.
    """
    timeframe = timeframe_of(candles)
    if timeframe is None:
        return None

    _, ends_at = observation_window(event_at, config=config)
    after = post_event_candles(
        candles, pair=pair, timeframe=timeframe, event_at=event_at, until=ends_at
    )
    if len(after) < config.min_post_event_candles:
        return None

    before = prepare_series(list(candles), pair=pair, timeframe=timeframe, as_of=event_at)
    origin = before[-1].close if before else after[0].open
    highest = max(candle.high.value for candle in after)
    lowest = min(candle.low.value for candle in after)
    computed_at = after[-1].close_time

    return PostNewsLevels(
        source=ENGINE_SOURCE,
        event_id=event_id,
        pair=pair,
        post_news_high=Price(highest),
        post_news_low=Price(lowest),
        impulse_origin=origin,
        first_retest_level=_first_retest_level(
            origin, highest=highest, lowest=lowest, ratio=config.retest_retracement_ratio
        ),
        computed_at=computed_at,
        created_at=computed_at,
        updated_at=computed_at,
    )


def is_retest_reached(
    price: Price,
    *,
    levels: PostNewsLevels,
    atr_reference: Decimal | None,
    config: PostNewsEngineConfig,
) -> bool:
    """Le prix est-il revenu dans la tolerance du premier retest ?

    Repond `False` dans les deux cas ou la question ne peut pas etre tranchee
    — pas de niveau de retest, ou pas d'ATR pour dimensionner la tolerance.
    C'est le sens conservateur : `False` bloque le passage a `READY`, donc
    l'absence de mesure ne peut jamais ouvrir un droit d'execution.
    """
    if levels.first_retest_level is None or atr_reference is None or atr_reference <= 0:
        return False
    tolerance = atr_reference * config.retest_tolerance_atr
    return abs(price.value - levels.first_retest_level.value) <= tolerance


def _first_retest_level(
    origin: Price, *, highest: Decimal, lowest: Decimal, ratio: Decimal
) -> Price | None:
    """Retracement de l'impulsion, `None` si l'impulsion n'a pas de sens net.

    Une extension identique de part et d'autre de l'origine est un
    aller-retour : il n'existe alors aucune impulsion a retester, et proposer
    quand meme un niveau reviendrait a choisir un sens au hasard.
    """
    up = highest - origin.value
    down = origin.value - lowest
    if up == down:
        return None
    extreme = highest if up > down else lowest
    return Price(origin.value + (extreme - origin.value) * ratio)


__all__ = [
    "compute_post_news_levels",
    "is_retest_reached",
]
