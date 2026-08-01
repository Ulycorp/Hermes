"""Lecture de la reaction du marche a une publication (plan section 10.5).

On mesure sept choses : direction devise, direction paire, mouvement du taux
2 ans, amplitude, tenue, retracement, contradiction prix/taux.

Deux decisions de mesure gouvernent tout le module :

1. **La reference est le dernier prix connu avant la publication**, et l'ATR
   de reference se calcule sur les seules bougies anterieures. Mesurer un
   spike avec un ATR que ce spike a lui-meme gonfle rendrait toute
   publication « normale » — l'echelle doit venir d'avant l'evenement.
2. **Une bougie a cheval sur l'instant de publication est ecartee** : elle
   melange le prix d'avant et le prix d'apres, et corromprait les deux jambes
   de la mesure.

Le document precise que « la reaction sert d'estimation de surprise si le
consensus fiable manque ». Le moteur ne repond donc jamais « pas de surprise »
en l'absence de consensus : il rend la reaction observee comme estimateur
(`surprise_proxy`, en unites d'ATR) accompagnee de la qualite de donnee qui
dit a quel point cette lecture est degradee.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal

from domain.enums import DataQualityStatus, Direction, Timeframe
from domain.models import Candle, Pair, Price
from domain.models.postnews import MarketReaction
from engines.postnews.config import PostNewsEngineConfig
from engines.technical import atr, prepare_series

#: Emetteur inscrit sur les objets produits par ce moteur.
ENGINE_SOURCE = "postnews-engine"

_ZERO = Decimal(0)
_HUNDRED = Decimal(100)


def observation_window(
    event_at: datetime, *, config: PostNewsEngineConfig
) -> tuple[datetime, datetime]:
    """Bornes de la fenetre de lecture : `[T+0, T+reaction_window[`.

    La borne basse reste la publication elle-meme : les extremes du spike
    font partie des niveaux laisses, meme si aucune conclusion n'est tiree
    avant `spike_observation_minutes`.
    """
    return (event_at, event_at + timedelta(minutes=config.reaction_window_minutes))


def timeframe_of(candles: Sequence[Candle]) -> Timeframe | None:
    """Unite de temps de la serie, `None` si la serie est vide.

    L'homogeneite n'est pas verifiee ici : `prepare_series` refuse toute
    bougie d'un autre timeframe, et c'est la seule barriere qui doit exister.
    """
    return candles[0].timeframe if candles else None


def post_event_candles(
    candles: Sequence[Candle],
    *,
    pair: Pair,
    timeframe: Timeframe,
    event_at: datetime,
    until: datetime,
) -> list[Candle]:
    """Bougies cloturees entierement posterieures a la publication."""
    prepared = prepare_series(list(candles), pair=pair, timeframe=timeframe, as_of=until)
    return [candle for candle in prepared if candle.open_time >= event_at]


def reference_atr(series: Sequence[Candle], *, config: PostNewsEngineConfig) -> Decimal | None:
    """ATR d'avant publication, `None` si le warmup n'est pas atteint.

    `None` n'est pas remplace par une valeur de repli : sans echelle de
    volatilite, l'amplitude reste exprimee en unites de cotation et la
    significativite n'est simplement pas jugeable.
    """
    values = atr(
        [candle.high.value for candle in series],
        [candle.low.value for candle in series],
        [candle.close.value for candle in series],
        config.atr_period,
    )
    for value in reversed(values):
        if value is not None and value > 0:
            return value
    return None


def measure_reaction(
    candles: Sequence[Candle],
    *,
    event_id: str,
    pair: Pair,
    currency: str,
    event_at: datetime,
    yield_before_bp: Decimal | None,
    yield_after_bp: Decimal | None,
    config: PostNewsEngineConfig,
) -> MarketReaction:
    """Lecture complete de la reaction sur la fenetre T+0 -> T+reaction_window.

    `yield_before_bp` / `yield_after_bp` sont les rendements 2 ans de
    `currency` en points de base. Absents, ils ne deviennent pas zero : le
    mouvement de taux et la contradiction restent `None`, et la lecture est
    marquee degradee.

    Leve `ValueError` si `currency` n'appartient pas a `pair` : c'est un
    cablage faux, pas une donnee manquante.
    """
    normalised = currency.upper()
    if normalised not in pair.currencies:
        msg = f"devise hors paire : {normalised} n'est ni la base ni la cotation de {pair}"
        raise ValueError(msg)

    starts_at, ends_at = observation_window(event_at, config=config)
    yield_move = (
        None
        if yield_before_bp is None or yield_after_bp is None
        else yield_after_bp - yield_before_bp
    )

    timeframe = timeframe_of(candles)
    if timeframe is None:
        return _unobserved(
            event_id=event_id,
            pair=pair,
            currency=normalised,
            starts_at=starts_at,
            ends_at=ends_at,
            yield_move=yield_move,
        )

    before = prepare_series(list(candles), pair=pair, timeframe=timeframe, as_of=event_at)
    after = post_event_candles(
        candles, pair=pair, timeframe=timeframe, event_at=event_at, until=ends_at
    )
    if not after:
        return _unobserved(
            event_id=event_id,
            pair=pair,
            currency=normalised,
            starts_at=starts_at,
            ends_at=ends_at,
            yield_move=yield_move,
        )

    reference = before[-1].close if before else after[0].open
    direction_pair, amplitude = _impulse(reference, after)
    direction_currency = _currency_direction(direction_pair, pair=pair, currency=normalised)
    atr_before = reference_atr(before, config=config)
    amplitude_atr = amplitude / atr_before if atr_before is not None else None
    retracement = _retracement_pct(reference, after, direction=direction_pair, amplitude=amplitude)

    degraded = (
        not before
        or len(after) < config.min_post_event_candles
        or atr_before is None
        or yield_move is None
    )
    return MarketReaction(
        source=ENGINE_SOURCE,
        event_id=event_id,
        currency=normalised,
        pair=pair,
        direction_currency=direction_currency,
        direction_pair=direction_pair,
        two_year_yield_move_bp=yield_move,
        amplitude=amplitude,
        amplitude_atr=amplitude_atr,
        held=None if retracement is None else retracement <= config.held_max_retracement_pct,
        retracement_pct=retracement,
        contradiction=_contradiction(
            yield_move, direction=direction_currency, threshold_bp=config.contradiction_threshold_bp
        ),
        surprise_proxy=_surprise_proxy(amplitude_atr, direction=direction_currency),
        observed_from=starts_at,
        observed_to=after[-1].close_time,
        quality=DataQualityStatus.STALE if degraded else DataQualityStatus.FRESH,
        created_at=after[-1].close_time,
        updated_at=after[-1].close_time,
    )


def is_significant_reaction(
    reaction: MarketReaction, *, config: PostNewsEngineConfig
) -> bool | None:
    """Le marche a-t-il reellement reagi ? `None` = non jugeable.

    Sans ATR de reference, l'amplitude n'est comparable a rien : repondre
    `False` reviendrait a affirmer une absence de reaction qui n'a pas ete
    constatee.
    """
    if reaction.amplitude_atr is None:
        return None
    return reaction.amplitude_atr >= config.min_amplitude_atr


def _unobserved(
    *,
    event_id: str,
    pair: Pair,
    currency: str,
    starts_at: datetime,
    ends_at: datetime,
    yield_move: Decimal | None,
) -> MarketReaction:
    """Reaction non observee : aucune mesure, aucune valeur de remplacement.

    La contradiction reste `None` meme quand le taux est connu : sans lecture
    de prix, il n'y a rien a contredire.
    """
    return MarketReaction(
        source=ENGINE_SOURCE,
        event_id=event_id,
        currency=currency,
        pair=pair,
        two_year_yield_move_bp=yield_move,
        observed_from=starts_at,
        observed_to=ends_at,
        quality=DataQualityStatus.MISSING,
        created_at=ends_at,
        updated_at=ends_at,
    )


def _impulse(reference: Price, after: Sequence[Candle]) -> tuple[Direction | None, Decimal]:
    """Sens et amplitude du mouvement, depuis le prix d'avant publication.

    Une extension strictement egale des deux cotes est un aller-retour : le
    sens reste indetermine, alors que l'amplitude, elle, a bien ete observee.
    """
    highest = max(candle.high.value for candle in after)
    lowest = min(candle.low.value for candle in after)
    up = highest - reference.value
    down = reference.value - lowest
    amplitude = max(up, down, _ZERO)
    if up > down:
        return (Direction.LONG, amplitude)
    if down > up:
        return (Direction.SHORT, amplitude)
    return (None, amplitude)


def _currency_direction(
    direction_pair: Direction | None, *, pair: Pair, currency: str
) -> Direction | None:
    """Sens de la devise impactee : `LONG` quand elle s'apprecie."""
    if direction_pair is None:
        return None
    return direction_pair if currency == pair.base else direction_pair.opposite


def _retracement_pct(
    reference: Price,
    after: Sequence[Candle],
    *,
    direction: Direction | None,
    amplitude: Decimal,
) -> Decimal | None:
    """Part du mouvement rendue en fin de fenetre, en pourcentage.

    Peut depasser 100 : le marche a alors efface l'impulsion et l'a prolongee
    en sens inverse, ce qui est une information, pas une anomalie a borner.
    """
    if direction is None or amplitude <= 0:
        return None
    last_close = after[-1].close.value
    retained = (
        last_close - reference.value
        if direction is Direction.LONG
        else reference.value - last_close
    )
    return max(_ZERO, (amplitude - retained) / amplitude * _HUNDRED)


def _contradiction(
    yield_move: Decimal | None, *, direction: Direction | None, threshold_bp: Decimal
) -> bool | None:
    """Le taux 2 ans contredit-il la lecture du prix ?

    Une devise s'apprecie normalement quand son rendement 2 ans monte. Le
    document ne fait du taux qu'un « signal de mauvaise interpretation » : il
    infirme, il ne confirme pas. D'ou l'asymetrie assumee — sans donnee de
    taux, ou sans direction de prix, la reponse est `None`, jamais `False`.
    """
    if yield_move is None or direction is None:
        return None
    if abs(yield_move) < threshold_bp:
        return False
    appreciating = direction is Direction.LONG
    yield_falling = yield_move < 0
    return appreciating == yield_falling


def _surprise_proxy(
    amplitude_atr: Decimal | None, *, direction: Direction | None
) -> Decimal | None:
    """Reaction observee convertie en estimateur de surprise signe (section 10.5)."""
    if amplitude_atr is None or direction is None:
        return None
    return amplitude_atr if direction is Direction.LONG else -amplitude_atr


__all__ = [
    "ENGINE_SOURCE",
    "is_significant_reaction",
    "measure_reaction",
    "observation_window",
    "post_event_candles",
    "reference_atr",
    "timeframe_of",
]
