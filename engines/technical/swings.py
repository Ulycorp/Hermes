"""Detection deterministe des swings (PLAN section 26, strategie section 4).

Regle metier :

    Swing High = plus haut strictement superieur aux N bougies precedentes
                 ET aux N bougies suivantes (idem en miroir pour le Swing Low).

Consequences structurelles :

- une egalite d'extremes n'est pas un swing (comparaisons strictes) ;
- le swing a l'indice i n'existe qu'une fois la bougie i+N cloturee :
  `confirmed_at` = close_time de cette bougie. Les candidats trop proches de
  la fin de serie ne sont **pas** emis — c'est l'absence de look-ahead par
  construction : allonger la serie ne modifie jamais un swing deja confirme.
"""

from collections.abc import Sequence
from decimal import Decimal

from domain.enums import SwingKind
from domain.models import Candle, Swing
from engines.technical.config import SwingConfig


def detect_swings(
    candles: Sequence[Candle],
    *,
    config: SwingConfig,
    atr_values: Sequence[Decimal | None] | None = None,
) -> list[Swing]:
    """Detecte les swings confirmes d'une serie de bougies cloturees.

    Args:
        candles: serie triee de bougies cloturees (voir `prepare_series`).
        config: parametres N et filtre de prominence.
        atr_values: serie ATR alignee sur `candles` (None pendant le warmup).
            Requise seulement si le filtre `min_prominence_atr` est actif.

    La prominence d'un swing high est la distance entre son plus haut et le
    plus bas de la fenetre [i-N, i+N] (miroir pour un swing low).
    """
    if atr_values is not None and len(atr_values) != len(candles):
        msg = "serie ATR non alignee sur la serie de bougies"
        raise ValueError(msg)

    lookback = config.lookback
    swings: list[Swing] = []

    for i in range(lookback, len(candles) - lookback):
        window = candles[i - lookback : i + lookback + 1]
        candidate = candles[i]

        is_high = all(
            candidate.high.value > other.high.value
            for j, other in enumerate(window)
            if j != lookback
        )
        is_low = all(
            candidate.low.value < other.low.value for j, other in enumerate(window) if j != lookback
        )
        if not (is_high or is_low):
            continue

        window_low = min(other.low.value for other in window)
        window_high = max(other.high.value for other in window)

        for kind, matched in ((SwingKind.HIGH, is_high), (SwingKind.LOW, is_low)):
            if not matched:
                continue
            if kind is SwingKind.HIGH:
                price = candidate.high
                prominence = price.value - window_low
            else:
                price = candidate.low
                prominence = window_high - price.value

            atr_at_swing = atr_values[i] if atr_values is not None else None
            atr_distance: Decimal | None = None
            if atr_at_swing is not None and atr_at_swing > 0:
                atr_distance = prominence / atr_at_swing

            if config.min_prominence_atr > 0 and (
                atr_distance is None or atr_distance < config.min_prominence_atr
            ):
                # Filtre actif : sans ATR verifiable ou sous le seuil -> ecarte.
                continue

            swings.append(
                Swing(
                    kind=kind,
                    at=candidate.open_time,
                    price=price,
                    prominence=prominence,
                    atr_distance=atr_distance,
                    confirmed_at=candles[i + lookback].close_time,
                )
            )

    return swings
