"""Carte des niveaux intraday (plan sections 9.1 a 9.5).

Ce module ne produit que des constats de prix : ou sont les extremes, ou sont
les bords du range, ce que la nuit a fait aux zones H4. Il ne rend jamais
TRADE, WAIT ou NO_TRADE — l'arbitrage appartient a Hermes, le veto au Risk
Engine.

Deux definitions que le document demande explicitement de documenter :

- **frontiere de journee du PDH/PDL** (section 9.2). Le PDH et le PDL sont
  calcules sur la **journee ouvree precedente** au sens du calendrier
  (`previous_trading_day`, week-end et feries sautes) et sur les bornes de la
  journee logique (`trading_day_bounds`, 23h00 -> 22h59:59 Paris), pas sur la
  date UTC. Consequence voulue : le PDH du lundi est celui du vendredi, et il
  inclut la seance americaine du vendredi soir, qui est ou se forment la
  plupart des extremes de fin de semaine ;
- **cassure d'une zone** (section 9.5). Une cassure se juge sur la
  **cloture** uniquement : une meche qui traverse la zone et revient est une
  reaction, pas une cassure (TECH-011).
"""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from domain.enums import (
    IntradayLevelType,
    OvernightZoneStatus,
    TradingSession,
    ZoneStatus,
    ZoneType,
)
from domain.models import Candle, Pair, Price, SessionRange, Zone
from domain.models.intraday import (
    IntradayLevel,
    IntradayMap,
    LiquidityPool,
    OvernightZoneOutcome,
)
from engines.calendar import TradingCalendarService
from engines.intraday.config import IntradayEngineConfig
from engines.intraday.series import prepared, session_bounds, slice_between
from engines.intraday.versions import INTRADAY_ENGINE_VERSION
from engines.intraday.vwap import VWAP_UNAVAILABLE, session_vwap

#: Provenance des entites persistees produites par ce moteur.
SOURCE = "intraday-engine"

#: Zones dont le sort de la nuit merite encore d'etre suivi : une zone deja
#: cassee ou expiree avant la nuit n'est plus un niveau de la carte.
_LIVE_ZONE_STATUSES = frozenset({ZoneStatus.CANDIDATE, ZoneStatus.ACTIVE, ZoneStatus.FLIPPED})


def previous_day_high_low(
    candles: Sequence[Candle],
    *,
    pair: Pair,
    trading_date: date,
    calendar: TradingCalendarService,
    at: datetime,
) -> tuple[IntradayLevel, IntradayLevel] | None:
    """PDH et PDL de la journee ouvree precedente (section 9.2).

    Rend `None` si aucune bougie cloturee ne couvre cette journee : un PDH
    calcule sur une serie vide serait un niveau invente.

    Args:
        candles: serie couvrant au moins la journee precedente. Le timeframe
            est libre, la frontiere de journee ne depend pas de lui.
        at: instant d'observation ; les bougies cloturees apres sont ecartees.
    """
    previous = calendar.previous_trading_day(trading_date)
    start, end = calendar.trading_day_bounds(previous)
    window = slice_between(prepared(candles, pair=pair, as_of=at), start=start, end=end)
    if not window:
        return None

    timeframe = window[0].timeframe
    high = max(candle.high.value for candle in window)
    low = min(candle.low.value for candle in window)
    return (
        IntradayLevel(
            pair=pair,
            type=IntradayLevelType.PDH,
            price=Price(high),
            valid_for=trading_date,
            source_timeframe=timeframe,
            computed_at=at,
        ),
        IntradayLevel(
            pair=pair,
            type=IntradayLevelType.PDL,
            price=Price(low),
            valid_for=trading_date,
            source_timeframe=timeframe,
            computed_at=at,
        ),
    )


def asia_range(
    candles: Sequence[Candle],
    *,
    pair: Pair,
    trading_date: date,
    trading_day_id: UUID,
    calendar: TradingCalendarService,
    at: datetime,
    atr_value: Decimal | None = None,
) -> SessionRange | None:
    """Range asiatique 01h00-08h00 Paris (section 9.3).

    `finalized_at` n'est pose que si `at` a depasse 08h00 : avant, le range
    est encore en construction et **ne doit pas servir de base a un
    breakout** — un bord qui bouge encore n'est pas un bord.

    `range_size_atr` reste `None` si aucun ATR n'est fourni : une taille de
    range non normalisee est une information, une normalisation inventee est
    une erreur.
    """
    start, end = calendar.asia_range_bounds(trading_date)
    window = slice_between(prepared(candles, pair=pair, as_of=at), start=start, end=end)
    if not window:
        return None

    high = max(candle.high.value for candle in window)
    low = min(candle.low.value for candle in window)
    size = high - low
    return SessionRange(
        source=SOURCE,
        created_at=at,
        updated_at=at,
        trading_day_id=trading_day_id,
        trading_date=trading_date,
        pair=pair,
        session=TradingSession.ASIA,
        starts_at=start,
        ends_at=end,
        high=Price(high),
        low=Price(low),
        range_size=size,
        range_size_atr=(size / atr_value if atr_value is not None and atr_value > 0 else None),
        finalized_at=end if at >= end else None,
    )


def asia_range_levels(
    session_range: SessionRange, *, at: datetime
) -> tuple[IntradayLevel, IntradayLevel]:
    """Bords du range asiatique, exposes comme niveaux de la carte."""
    return (
        IntradayLevel(
            pair=session_range.pair,
            type=IntradayLevelType.ASIA_HIGH,
            price=session_range.high,
            valid_for=session_range.trading_date,
            computed_at=at,
        ),
        IntradayLevel(
            pair=session_range.pair,
            type=IntradayLevelType.ASIA_LOW,
            price=session_range.low,
            valid_for=session_range.trading_date,
            computed_at=at,
        ),
    )


def session_high_low(
    candles: Sequence[Candle],
    *,
    pair: Pair,
    at: datetime,
    calendar: TradingCalendarService,
) -> tuple[IntradayLevel, IntradayLevel] | None:
    """Extremes de la session en cours, mis a jour dynamiquement (section 9.4).

    La fenetre va du debut de la session contenant `at` jusqu'a `at` : ces
    niveaux sont vivants, ils se deplacent tant que la session dure.
    """
    start, _ = session_bounds(at, calendar=calendar)
    window = slice_between(prepared(candles, pair=pair, as_of=at), start=start, end=at)
    if not window:
        return None

    trading_date = calendar.trading_day_id(at)
    timeframe = window[0].timeframe
    high = max(candle.high.value for candle in window)
    low = min(candle.low.value for candle in window)
    return (
        IntradayLevel(
            pair=pair,
            type=IntradayLevelType.SESSION_HIGH,
            price=Price(high),
            valid_for=trading_date,
            source_timeframe=timeframe,
            computed_at=at,
        ),
        IntradayLevel(
            pair=pair,
            type=IntradayLevelType.SESSION_LOW,
            price=Price(low),
            valid_for=trading_date,
            source_timeframe=timeframe,
            computed_at=at,
        ),
    )


def _origin_side(zone: Zone, window: Sequence[Candle]) -> int:
    """Cote d'ou le prix aborde la zone : +1 au-dessus, -1 en dessous, 0 inconnu.

    Le cote decide de ce qu'est une cassure : sortir par le bas quand on
    venait du haut. Sans cote identifiable, aucune cassure n'est prononcee —
    « ne sait pas » ne doit pas devenir « n'a pas casse » de facon invisible,
    et le statut reste au plus TOUCHED.
    """
    for candle in window:
        if candle.close.value > zone.upper_bound.value:
            return 1
        if candle.close.value < zone.lower_bound.value:
            return -1
        if _touches(candle, zone):
            break
    if zone.type is ZoneType.SUPPORT:
        return 1
    if zone.type is ZoneType.RESISTANCE:
        return -1
    return 0


def _touches(candle: Candle, zone: Zone) -> bool:
    """La bougie a-t-elle penetre la zone, meche comprise ?"""
    return (
        candle.low.value <= zone.upper_bound.value and candle.high.value >= zone.lower_bound.value
    )


def _zone_outcome(zone: Zone, window: Sequence[Candle]) -> OvernightZoneOutcome:
    side = _origin_side(zone, window)
    contact: Candle | None = next((candle for candle in window if _touches(candle, zone)), None)
    if contact is None:
        return OvernightZoneOutcome(zone_id=zone.zone_id, status=OvernightZoneStatus.ACTIVE)

    after = [candle for candle in window if candle.open_time >= contact.open_time]
    if side != 0:
        broken = next(
            (
                candle
                for candle in after
                if (side == 1 and candle.close.value < zone.lower_bound.value)
                or (side == -1 and candle.close.value > zone.upper_bound.value)
            ),
            None,
        )
        if broken is not None:
            return OvernightZoneOutcome(
                zone_id=zone.zone_id,
                status=OvernightZoneStatus.BROKEN,
                touched_at=contact.close_time,
                price=broken.close,
            )

    # Extreme atteint dans la zone : c'est la profondeur de la reaction, pas
    # la cloture, qui dit jusqu'ou le marche est alle chercher.
    extreme = (
        min(candle.low.value for candle in after)
        if side >= 0
        else max(candle.high.value for candle in after)
    )
    last = after[-1]
    rejected = (side == 1 and last.close.value > zone.upper_bound.value) or (
        side == -1 and last.close.value < zone.lower_bound.value
    )
    return OvernightZoneOutcome(
        zone_id=zone.zone_id,
        status=OvernightZoneStatus.REJECTED if rejected else OvernightZoneStatus.TOUCHED,
        touched_at=contact.close_time,
        price=Price(extreme),
    )


def overnight_zone_outcomes(
    zones: Sequence[Zone],
    candles: Sequence[Candle],
    *,
    pair: Pair,
    from_utc: datetime,
    to_utc: datetime,
) -> tuple[OvernightZoneOutcome, ...]:
    """Sort de chaque zone pendant la nuit (section 9.5).

    Une cassure se juge **sur la cloture** : une meche qui traverse et revient
    est une reaction (TECH-011). REJECTED demande en plus que la derniere
    cloture de la fenetre soit revenue du cote d'ou le prix venait.

    Rend un tuple **vide** si aucune bougie cloturee ne couvre la fenetre :
    l'absence d'observation n'est pas un ensemble de zones actives.
    """
    window = slice_between(prepared(candles, pair=pair, as_of=to_utc), start=from_utc, end=to_utc)
    if not window:
        return ()
    return tuple(_zone_outcome(zone, window) for zone in zones)


def liquidity_pools(
    levels: Sequence[IntradayLevel],
    *,
    reference: Price,
    config: IntradayEngineConfig,
) -> tuple[LiquidityPool, ...]:
    """Poches de liquidite deduites des extremes de la carte (section 9.8).

    Les stops s'accumulent derriere les extremes : au-dessus d'un plus haut,
    en dessous d'un plus bas. Un niveau situe exactement au prix de reference
    est ignore — il n'a pas de cote, donc pas de poche identifiable.
    """
    allowed = set(config.pool_level_types)
    pools: list[LiquidityPool] = []
    for level in levels:
        if level.type not in allowed or level.price.value == reference.value:
            continue
        pools.append(
            LiquidityPool(
                pair=level.pair,
                price=level.price,
                side="ABOVE" if level.price.value > reference.value else "BELOW",
                level_type=level.type,
            )
        )
    return tuple(sorted(pools, key=lambda pool: pool.price.value))


def _overnight_levels(
    zones: Sequence[Zone],
    outcomes: Sequence[OvernightZoneOutcome],
    *,
    pair: Pair,
    trading_date: date,
    reference: Price,
    at: datetime,
) -> tuple[IntradayLevel, ...]:
    """Zones H4 survivantes, exposees comme niveaux orientes par le prix.

    Le bord retenu est celui que le prix rencontrerait en premier : le haut
    d'un support, le bas d'une resistance. Viser le centre d'une zone
    reviendrait a supposer qu'elle sera penetree de moitie.
    """
    by_zone = {outcome.zone_id: outcome for outcome in outcomes}
    levels: list[IntradayLevel] = []
    for zone in zones:
        outcome = by_zone.get(zone.zone_id)
        if outcome is not None and outcome.status is OvernightZoneStatus.BROKEN:
            continue
        below = zone.upper_bound.value < reference.value
        levels.append(
            IntradayLevel(
                pair=pair,
                type=(
                    IntradayLevelType.H4_OVERNIGHT_SUPPORT
                    if below
                    else IntradayLevelType.H4_OVERNIGHT_RESISTANCE
                ),
                price=zone.upper_bound if below else zone.lower_bound,
                valid_for=trading_date,
                source_timeframe=zone.timeframe,
                score=zone.score.total,
                zone_id=zone.zone_id,
                computed_at=at,
                touched_at=outcome.touched_at if outcome is not None else None,
            )
        )
    return tuple(levels)


def build_intraday_map(
    *,
    pair: Pair,
    trading_date: date,
    trading_day_id: UUID,
    at: datetime,
    calendar: TradingCalendarService,
    config: IntradayEngineConfig,
    intraday_candles: Sequence[Candle],
    history_candles: Sequence[Candle] | None = None,
    overnight_zones: Sequence[Zone] = (),
    extra_levels: Sequence[IntradayLevel] = (),
    atr_value: Decimal | None = None,
) -> IntradayMap:
    """Assemble la carte du jour (section 9.1).

    Args:
        intraday_candles: serie fine de la journee (M15 ou H1) ; sert au
            range asiatique, aux extremes de session, au VWAP et au sort des
            zones nocturnes.
        history_candles: serie couvrant la journee ouvree precedente. A
            defaut, `intraday_candles` est reutilisee — elle convient si
            l'historique fourni remonte assez loin, sinon le PDH/PDL est
            simplement absent et signale.
        overnight_zones: zones H4 vivantes a l'entree de la nuit.
        extra_levels: niveaux produits par d'autres moteurs (post-news de la
            section 10) et repris tels quels, sans etre recalcules ici.
        atr_value: ATR de reference. Absent, `range_size_atr` reste `None`.

    Chaque source indisponible produit un avertissement nomme : une carte
    incomplete doit se voir, jamais se deviner.
    """
    warnings: list[str] = []
    levels: list[IntradayLevel] = list(extra_levels)

    history = intraday_candles if history_candles is None else history_candles
    previous_day = previous_day_high_low(
        history, pair=pair, trading_date=trading_date, calendar=calendar, at=at
    )
    if previous_day is None:
        warnings.append("PDH_PDL_UNAVAILABLE : aucune bougie sur la journee ouvree precedente")
    else:
        levels.extend(previous_day)

    session_range = asia_range(
        intraday_candles,
        pair=pair,
        trading_date=trading_date,
        trading_day_id=trading_day_id,
        calendar=calendar,
        at=at,
        atr_value=atr_value,
    )
    if session_range is None:
        warnings.append("ASIA_RANGE_UNAVAILABLE : aucune bougie sur 01h-08h")
    else:
        levels.extend(asia_range_levels(session_range, at=at))
        if not session_range.is_final:
            warnings.append("ASIA_RANGE_IN_PROGRESS : range non finalise, breakout non exploitable")
        if session_range.range_size_atr is None:
            warnings.append("ASIA_RANGE_ATR_UNAVAILABLE : taille de range non normalisee")

    session_levels = session_high_low(intraday_candles, pair=pair, at=at, calendar=calendar)
    if session_levels is None:
        warnings.append("SESSION_EXTREMES_UNAVAILABLE : aucune bougie sur la session en cours")
    else:
        levels.extend(session_levels)

    vwap = session_vwap(
        intraday_candles,
        pair=pair,
        trading_date=trading_date,
        calendar=calendar,
        config=config,
        at=at,
    )
    if vwap.value is not None:
        levels.append(
            IntradayLevel(
                pair=pair,
                type=IntradayLevelType.SESSION_VWAP,
                price=vwap.value,
                valid_for=trading_date,
                computed_at=at,
            )
        )
    else:
        warnings.append(f"{VWAP_UNAVAILABLE} : {vwap.reason}")

    series = prepared(intraday_candles, pair=pair, as_of=at)
    reference = series[-1].close if series else None
    live_zones = [zone for zone in overnight_zones if zone.status in _LIVE_ZONE_STATUSES]
    outcomes: tuple[OvernightZoneOutcome, ...] = ()
    if live_zones:
        # La nuit court de la cloture de la veille (debut de journee logique)
        # a la fin du range asiatique : ce que le prix a fait entre 23h et 01h
        # compte autant que la session asiatique elle-meme.
        night_start, _ = calendar.trading_day_bounds(trading_date)
        _, night_end = calendar.asia_range_bounds(trading_date)
        outcomes = overnight_zone_outcomes(
            live_zones,
            intraday_candles,
            pair=pair,
            from_utc=night_start,
            to_utc=min(at, night_end),
        )
        if not outcomes:
            warnings.append("OVERNIGHT_ZONES_UNOBSERVED : aucune bougie sur la fenetre nocturne")

    if reference is None:
        warnings.append("REFERENCE_PRICE_UNAVAILABLE : niveaux nocturnes et poches non orientes")
        pools: tuple[LiquidityPool, ...] = ()
    else:
        levels.extend(
            _overnight_levels(
                live_zones,
                outcomes,
                pair=pair,
                trading_date=trading_date,
                reference=reference,
                at=at,
            )
        )
        pools = liquidity_pools(levels, reference=reference, config=config)

    ordered = tuple(sorted(levels, key=lambda level: (level.price.value, level.type.value)))
    return IntradayMap(
        pair=pair,
        trading_date=trading_date,
        levels=ordered,
        asia_range=session_range,
        session_vwap=vwap,
        overnight_outcomes=outcomes,
        liquidity_pools=pools,
        generated_at=at,
        warnings=tuple(warnings),
        engine_version=INTRADAY_ENGINE_VERSION,
        config_fingerprint=config.fingerprint(),
    )


__all__ = [
    "SOURCE",
    "asia_range",
    "asia_range_levels",
    "build_intraday_map",
    "liquidity_pools",
    "overnight_zone_outcomes",
    "previous_day_high_low",
    "session_high_low",
]
