"""Construction d'une zone a partir d'un cluster de niveaux.

Enchainement (MASTER section 12) :

    niveaux -> bornes (+/- buffer ATR) -> interactions -> statut -> type

Definitions retenues, toutes deterministes :

- **touche** : la bougie intersecte l'intervalle de la zone ;
- **cassure** : la bougie **cloture** au-dela de la zone d'au moins
  `break_buffer_atr x ATR`, dans le sens oppose au cote d'approche
  (strategie technique §14.2 : « cassure + cloture hors zone ») — une meche
  qui traverse puis revient est une reaction, pas une rupture ;
- **reaction** : lors d'une touche, la bougie cloture du cote defendu **et**
  le prix s'eloigne ensuite d'au moins `reaction_min_move_atr x ATR` dans les
  `reaction_lookahead` bougies suivantes ;
- **flip** : apres une cassure, une touche est defendue depuis le nouveau
  cote (l'ancienne resistance tient comme support, ou l'inverse).

Toutes les bougies de la serie sont examinees : une zone represente une aire
de prix, et les reactions qui l'ont formee comptent autant que les suivantes.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid5

from domain.enums import Timeframe, ZoneStatus, ZoneType
from domain.models import CandidateLevel, Candle, Pair, Price, Zone, ZoneScore
from engines.zones.config import ZoneEngineConfig
from engines.zones.versions import algorithm_version

_VERSION = algorithm_version("zones")

#: Espace de nommage des identifiants de zone. Un identifiant derive du
#: niveau fondateur : la meme zone garde le meme id d'un calcul a l'autre,
#: y compris apres changement de version d'algorithme (le suivi de lignage
#: complet apres fusion de clusters reste au backlog P3-002).
ZONE_NAMESPACE = uuid5(NAMESPACE_URL, "https://hermes-forex/zones")

_BELOW = -1
_INSIDE = 0
_ABOVE = 1


@dataclass(frozen=True)
class Interactions:
    """Bilan des interactions du prix avec une zone."""

    touch_count: int
    reaction_count: int
    max_reaction_atr: Decimal | None
    last_touch_at: datetime | None
    last_reaction_at: datetime | None
    broken_at: datetime | None
    flipped_at: datetime | None
    candles_since_last_touch: int | None


def zone_identifier(pair: Pair, timeframe: Timeframe, founder: CandidateLevel) -> UUID:
    """Identifiant deterministe derive du niveau fondateur du cluster."""
    stamp = founder.at.strftime("%Y-%m-%dT%H:%M:%SZ")
    key = f"{pair}|{timeframe.value}|{stamp}|{founder.origin.value}|{founder.price.value}"
    return uuid5(ZONE_NAMESPACE, key)


def _side(price: Decimal, low: Decimal, high: Decimal) -> int:
    if price < low:
        return _BELOW
    if price > high:
        return _ABOVE
    return _INSIDE


def scan_interactions(
    candles: Sequence[Candle],
    *,
    low: Decimal,
    high: Decimal,
    atr: Decimal,
    config: ZoneEngineConfig,
) -> Interactions:
    """Parcourt la serie et qualifie chaque interaction avec la zone."""
    interaction = config.interaction
    break_buffer = atr * interaction.break_buffer_atr
    reaction_threshold = atr * interaction.reaction_min_move_atr

    touch_count = 0
    reaction_count = 0
    max_reaction: Decimal | None = None
    last_touch_at: datetime | None = None
    last_reaction_at: datetime | None = None
    broken_at: datetime | None = None
    flipped_at: datetime | None = None
    last_touch_index: int | None = None

    #: Cote depuis lequel le prix aborde la zone (None tant qu'inconnu).
    approach_side: int | None = None
    #: Cote de rupture le plus recent (None si la zone n'a jamais casse).
    broken_side: int | None = None

    for index, candle in enumerate(candles):
        close_side = _side(candle.close.value, low, high)
        touches = candle.low.value <= high and candle.high.value >= low

        if touches:
            touch_count += 1
            last_touch_at = candle.close_time
            last_touch_index = index

            defended_side = broken_side if broken_side is not None else approach_side
            if defended_side is not None and close_side == defended_side:
                move = _move_away(
                    candles,
                    index,
                    low=low,
                    high=high,
                    side=defended_side,
                    lookahead=interaction.reaction_lookahead,
                )
                if move >= reaction_threshold:
                    reaction_count += 1
                    last_reaction_at = candle.close_time
                    amplitude = move / atr
                    if max_reaction is None or amplitude > max_reaction:
                        max_reaction = amplitude
                    if broken_side is not None:
                        # La zone tient dans son nouveau role : role inverse
                        # confirme par retest (strategie technique §14.3).
                        flipped_at = candle.close_time

        if close_side != _INSIDE:
            broke_up = close_side == _ABOVE and candle.close.value >= high + break_buffer
            broke_down = close_side == _BELOW and candle.close.value <= low - break_buffer
            crossed = approach_side is not None and close_side != approach_side
            if crossed and (broke_up or broke_down):
                broken_at = candle.close_time
                broken_side = close_side
                flipped_at = None
            approach_side = close_side

    candles_since = len(candles) - 1 - last_touch_index if last_touch_index is not None else None
    return Interactions(
        touch_count=touch_count,
        reaction_count=reaction_count,
        max_reaction_atr=max_reaction,
        last_touch_at=last_touch_at,
        last_reaction_at=last_reaction_at,
        broken_at=broken_at,
        flipped_at=flipped_at,
        candles_since_last_touch=candles_since,
    )


def _move_away(
    candles: Sequence[Candle],
    index: int,
    *,
    low: Decimal,
    high: Decimal,
    side: int,
    lookahead: int,
) -> Decimal:
    """Distance maximale parcourue hors de la zone apres une touche.

    Les bougies observees sont toutes anterieures ou egales a `as_of` : il
    s'agit d'un fait passe, pas d'un look-ahead.
    """
    window = candles[index : index + lookahead + 1]
    if side == _ABOVE:
        return max((candle.high.value - high for candle in window), default=Decimal(0))
    if side == _BELOW:
        return max((low - candle.low.value for candle in window), default=Decimal(0))
    return Decimal(0)


def resolve_status(interactions: Interactions, *, config: ZoneEngineConfig) -> ZoneStatus:
    """Determine le statut courant (PLAN section 36).

    L'expiration prime : une zone sans interaction depuis trop longtemps
    n'est plus exploitable, quel que soit son passe. Les horodatages de
    cassure et de flip restent renseignes pour ne pas perdre l'historique.
    """
    stale = (
        interactions.candles_since_last_touch is None
        or interactions.candles_since_last_touch > config.lifecycle.expiry_candles
    )
    if stale:
        return ZoneStatus.EXPIRED
    if interactions.flipped_at is not None:
        return ZoneStatus.FLIPPED
    if interactions.broken_at is not None:
        return ZoneStatus.BROKEN
    if interactions.touch_count >= config.lifecycle.min_touches_active:
        return ZoneStatus.ACTIVE
    return ZoneStatus.CANDIDATE


def _zone_type(low: Decimal, high: Decimal, reference: Decimal | None) -> ZoneType:
    if reference is None:
        return ZoneType.PIVOT
    if reference < low:
        return ZoneType.RESISTANCE
    if reference > high:
        return ZoneType.SUPPORT
    return ZoneType.PIVOT


def build_zone(
    cluster: Sequence[CandidateLevel],
    candles: Sequence[Candle],
    *,
    pair: Pair,
    timeframe: Timeframe,
    atr: Decimal,
    reference_price: Decimal | None,
    config: ZoneEngineConfig,
) -> Zone:
    """Assemble une zone complete (bornes, interactions, statut, type).

    Le score est laisse a zero : il est finalise apres le calcul des
    confluences multi-timeframes (PLAN section 41).
    """
    if not cluster:
        msg = "cluster vide : impossible de construire une zone"
        raise ValueError(msg)

    buffer = atr * config.bounds.atr_buffer_factor
    raw_low = min(level.price.value for level in cluster)
    raw_high = max(level.price.value for level in cluster)
    low = raw_low - buffer
    high = raw_high + buffer

    interactions = scan_interactions(candles, low=low, high=high, atr=atr, config=config)
    founder = min(cluster, key=lambda level: (level.at, level.origin.value, level.price.value))

    return Zone(
        zone_id=zone_identifier(pair, timeframe, founder),
        pair=pair,
        timeframe=timeframe,
        type=_zone_type(low, high, reference_price),
        lower_bound=Price(low),
        upper_bound=Price(high),
        status=resolve_status(interactions, config=config),
        score=ZoneScore(
            total=0,
            timeframe_weight=Decimal(0),
            touch_count=Decimal(0),
            reaction_amplitude=Decimal(0),
            recency=Decimal(0),
            confluence=Decimal(0),
            role_flip=Decimal(0),
        ),
        touch_count=interactions.touch_count,
        reaction_count=interactions.reaction_count,
        max_reaction_atr=interactions.max_reaction_atr,
        role_flipped=interactions.flipped_at is not None,
        level_count=len(cluster),
        origins=sorted({level.origin for level in cluster}, key=lambda origin: origin.value),
        first_seen_at=min(level.at for level in cluster),
        confirmed_at=max(level.confirmed_at for level in cluster),
        last_touch_at=interactions.last_touch_at,
        last_reaction_at=interactions.last_reaction_at,
        broken_at=interactions.broken_at,
        flipped_at=interactions.flipped_at,
        algorithm_version=_VERSION,
    )
