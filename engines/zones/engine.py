"""Assemblage de la carte des zones (MASTER section 12, PLAN section 38).

Pipeline complet :

    swings + bougies
        -> niveaux significatifs        (levels.py)
        -> clustering des niveaux       (clustering.py)
        -> intervalle de prix + buffer  (builder.py)
        -> interactions et statut       (builder.py)
        -> confluence multi-timeframe   (confluence.py)
        -> score                        (scoring.py)

Fonction pure : (bougies, configuration, as_of) -> `ZoneMap`. Memes entrees =
meme carte, octet pour octet. La barriere anti look-ahead est celle de la
phase 2 (`prepare_series`), reutilisee telle quelle.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal

from domain.enums import Timeframe
from domain.models import CandidateLevel, Candle, Pair, Price, TimeframeZones, Zone, ZoneMap
from engines.technical import TechnicalEngineConfig, atr, detect_swings, prepare_series
from engines.zones.builder import build_zone
from engines.zones.clustering import cluster_levels
from engines.zones.config import ZoneEngineConfig
from engines.zones.confluence import link_confluences
from engines.zones.levels import extract_levels
from engines.zones.scoring import score_zone
from engines.zones.versions import ZONE_ENGINE_VERSION


def _reference_price(
    prepared: Mapping[Timeframe, list[Candle]], config: ZoneEngineConfig
) -> Price | None:
    """Derniere cloture du timeframe le plus fin disponible.

    Un prix de reference unique pour toute la carte : sans cela, une meme
    zone pourrait etre typee SUPPORT en H1 et RESISTANCE en D1.
    """
    candidates = [tf for tf in config.zone_timeframes if prepared.get(tf)]
    if not candidates:
        return None
    finest = min(candidates, key=lambda tf: tf.duration)
    return prepared[finest][-1].close


def _build_timeframe(
    candles: list[Candle],
    *,
    pair: Pair,
    timeframe: Timeframe,
    reference_price: Decimal | None,
    config: ZoneEngineConfig,
    technical_config: TechnicalEngineConfig,
) -> tuple[TimeframeZones, dict[str, int | None]]:
    """Zones brutes d'un timeframe (sans confluence ni score final).

    Retourne aussi, par identifiant de zone, le nombre de bougies ecoulees
    depuis la derniere touche : la composante de recence en a besoin.
    """
    warnings: list[str] = []
    if not candles:
        return (
            TimeframeZones(
                timeframe=timeframe, candle_count=0, level_count=0, warnings=["NO_DATA"]
            ),
            {},
        )

    highs = [candle.high.value for candle in candles]
    lows = [candle.low.value for candle in candles]
    closes = [candle.close.value for candle in candles]
    atr_series = atr(highs, lows, closes, technical_config.atr_period)
    reference_atr = atr_series[-1]

    if reference_atr is None or reference_atr <= 0:
        warnings.append("INSUFFICIENT_DATA_ATR")
        return (
            TimeframeZones(
                timeframe=timeframe,
                candle_count=len(candles),
                level_count=0,
                warnings=warnings,
            ),
            {},
        )

    swings = detect_swings(candles, config=technical_config.swing, atr_values=atr_series)
    levels: list[CandidateLevel] = extract_levels(candles, swings, atr_series, config=config.levels)
    if not levels:
        warnings.append("NO_LEVELS")

    clusters = cluster_levels(levels, atr=reference_atr, config=config.cluster)
    zones = [
        build_zone(
            cluster,
            candles,
            pair=pair,
            timeframe=timeframe,
            atr=reference_atr,
            reference_price=reference_price,
            config=config,
        )
        for cluster in clusters
    ]

    since_touch: dict[str, int | None] = {}
    last_index_by_time = {candle.close_time: index for index, candle in enumerate(candles)}
    for zone in zones:
        if zone.last_touch_at is None:
            since_touch[str(zone.zone_id)] = None
        else:
            index = last_index_by_time.get(zone.last_touch_at)
            since_touch[str(zone.zone_id)] = len(candles) - 1 - index if index is not None else None

    return (
        TimeframeZones(
            timeframe=timeframe,
            atr=reference_atr,
            candle_count=len(candles),
            level_count=len(levels),
            zones=zones,
            warnings=warnings,
        ),
        since_touch,
    )


def build_zone_map(
    pair: Pair,
    as_of: datetime,
    series_by_timeframe: Mapping[Timeframe, Sequence[Candle]],
    *,
    config: ZoneEngineConfig,
    technical_config: TechnicalEngineConfig | None = None,
) -> ZoneMap:
    """Construit la carte des zones multi-timeframes.

    L'ordre d'affichage suit `config.zone_timeframes` (du superieur vers
    l'inferieur), conformement a la hierarchie Weekly > Daily > H4 > H1.
    """
    technical = technical_config or TechnicalEngineConfig()

    prepared: dict[Timeframe, list[Candle]] = {}
    for timeframe in config.zone_timeframes:
        raw = series_by_timeframe.get(timeframe)
        if raw is None:
            continue
        prepared[timeframe] = prepare_series(list(raw), pair=pair, timeframe=timeframe, as_of=as_of)

    reference = _reference_price(prepared, config)
    reference_value = reference.value if reference is not None else None

    views: dict[Timeframe, TimeframeZones] = {}
    since_touch: dict[str, int | None] = {}
    warnings: list[str] = []
    for timeframe in config.zone_timeframes:
        if timeframe not in prepared:
            continue
        view, recency = _build_timeframe(
            prepared[timeframe],
            pair=pair,
            timeframe=timeframe,
            reference_price=reference_value,
            config=config,
            technical_config=technical,
        )
        views[timeframe] = view
        since_touch.update(recency)
        if view.candle_count == 0:
            warnings.append(f"NO_DATA_{timeframe.value}")

    # Confluence : calculee sur l'ensemble des zones, tous timeframes.
    all_zones = [zone for view in views.values() for zone in view.zones]
    linked = link_confluences(all_zones)
    by_id = {str(zone.zone_id): zone for zone in linked}

    finalised: dict[Timeframe, TimeframeZones] = {}
    for timeframe, view in views.items():
        scored: list[Zone] = []
        for zone in view.zones:
            with_links = by_id[str(zone.zone_id)]
            score = score_zone(
                with_links,
                candles_since_touch=since_touch.get(str(zone.zone_id)),
                config=config.scoring,
            )
            scored.append(with_links.model_copy(update={"score": score}))

        scored.sort(key=lambda zone: (-zone.score.total, zone.lower_bound.value, str(zone.zone_id)))
        view_warnings = list(view.warnings)
        if len(scored) > config.max_zones_per_timeframe:
            dropped = len(scored) - config.max_zones_per_timeframe
            # Jamais de coupe muette : la troncature est declaree.
            view_warnings.append(f"ZONES_TRUNCATED:{dropped}")
            scored = scored[: config.max_zones_per_timeframe]

        finalised[timeframe] = view.model_copy(update={"zones": scored, "warnings": view_warnings})

    return ZoneMap(
        pair=pair,
        as_of=as_of,
        engine_version=ZONE_ENGINE_VERSION,
        config_fingerprint=config.fingerprint(),
        reference_price=reference,
        timeframes=finalised,
        warnings=warnings,
    )
