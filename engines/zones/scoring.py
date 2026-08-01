"""Score de qualite d'une zone (PLAN section 40).

Composantes imposees par le document :

    timeframe weight / touch count / reaction amplitude / recency /
    multi-timeframe confluence / role flip

Deux exigences explicites du document :

1. « Creer score separe des regles de decision » — le score informe, il ne
   decide pas. Aucun seuil metier n'est applique ici.
2. « Conserver les sous-scores pour audit » — chaque composante normalisee
   est retournee dans `ZoneScore`.

Toutes les composantes sont normalisees dans [0, 1], puis combinees par
moyenne ponderee et arrondies a l'entier sur 0-100.
"""

from decimal import ROUND_HALF_UP, Decimal

from domain.enums import Timeframe
from domain.models import Zone, ZoneScore
from engines.zones.config import ScoringConfig

_ONE = Decimal(1)
_ZERO = Decimal(0)


def _clamp(value: Decimal) -> Decimal:
    return max(_ZERO, min(_ONE, value))


def _touch_component(zone: Zone, config: ScoringConfig) -> Decimal:
    return _clamp(Decimal(zone.touch_count) / Decimal(config.touch_saturation))


def _reaction_component(zone: Zone, config: ScoringConfig) -> Decimal:
    if zone.max_reaction_atr is None:
        return _ZERO
    return _clamp(zone.max_reaction_atr / config.reaction_saturation_atr)


def _recency_component(candles_since_touch: int | None, config: ScoringConfig) -> Decimal:
    """Decroissance lineaire, exacte en Decimal (pas d'exponentielle)."""
    if candles_since_touch is None:
        return _ZERO
    span = Decimal(config.recency_span_candles)
    return _clamp(_ONE - Decimal(candles_since_touch) / span)


def _confluence_component(zone: Zone, config: ScoringConfig) -> Decimal:
    """Poids du timeframe le plus eleve en confluence avec la zone.

    Une zone H1 alignee sur une zone Weekly herite d'une confluence forte ;
    une zone isolee obtient zero.
    """
    if not zone.confluence:
        return _ZERO
    return _clamp(max(config.timeframe_weight(link.timeframe) for link in zone.confluence))


def score_zone(
    zone: Zone,
    *,
    candles_since_touch: int | None,
    config: ScoringConfig,
) -> ZoneScore:
    """Calcule le score et ses sous-scores."""
    timeframe_weight = _clamp(config.timeframe_weight(zone.timeframe))
    touch = _touch_component(zone, config)
    reaction = _reaction_component(zone, config)
    recency = _recency_component(candles_since_touch, config)
    confluence = _confluence_component(zone, config)
    role_flip = _ONE if zone.role_flipped else _ZERO

    weights = (
        (config.weight_timeframe, timeframe_weight),
        (config.weight_touch_count, touch),
        (config.weight_reaction, reaction),
        (config.weight_recency, recency),
        (config.weight_confluence, confluence),
        (config.weight_role_flip, role_flip),
    )
    total_weight = sum((weight for weight, _ in weights), _ZERO)
    weighted = sum((weight * value for weight, value in weights), _ZERO)
    ratio = weighted / total_weight if total_weight > 0 else _ZERO
    total = int((ratio * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))

    return ZoneScore(
        total=max(0, min(100, total)),
        timeframe_weight=timeframe_weight,
        touch_count=touch,
        reaction_amplitude=reaction,
        recency=recency,
        confluence=confluence,
        role_flip=role_flip,
    )


def timeframe_rank(timeframe: Timeframe) -> int:
    """Rang hierarchique : Weekly > Daily > H4 > H1 (strategie §5)."""
    return int(timeframe.duration.total_seconds())
