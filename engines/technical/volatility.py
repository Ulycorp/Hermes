"""Etat de volatilite par percentile d'ATR (PLAN section 30).

L'ATR courant est classe par son rang percentile dans une fenetre glissante
de son propre historique (meme paire, meme timeframe). Le percentile brut est
toujours conserve ; l'etat est None quand l'echantillon est trop petit pour
etre honnete — jamais devine.
"""

from collections.abc import Sequence
from decimal import Decimal

from domain.enums import VolatilityState
from domain.models import VolatilityAssessment
from engines.technical.config import VolatilityConfig
from engines.technical.indicators import percentile_rank
from engines.technical.versions import algorithm_version

_VERSION = algorithm_version("volatility")


def classify_percentile(percentile: Decimal, config: VolatilityConfig) -> VolatilityState:
    """Classe un percentile selon les seuils configures.

    Bornes (documentees, a valider par backtest — backlog P2-002) :
        p >= extreme -> EXTREME ; p >= high -> HIGH ; p <= low -> LOW ;
        sinon NORMAL.
    """
    if percentile >= config.extreme_threshold:
        return VolatilityState.EXTREME
    if percentile >= config.high_threshold:
        return VolatilityState.HIGH
    if percentile <= config.low_threshold:
        return VolatilityState.LOW
    return VolatilityState.NORMAL


def assess_volatility(
    atr_series: Sequence[Decimal | None],
    *,
    config: VolatilityConfig,
) -> VolatilityAssessment | None:
    """Evalue la volatilite a partir de la serie ATR alignee sur les bougies.

    Retourne None si aucun ATR n'est disponible (warmup incomplet).
    La fenetre percentile inclut la valeur courante et n'inclut jamais de
    valeur future (la serie est alignee sur des bougies cloturees).
    """
    history = [value for value in atr_series if value is not None]
    if not history:
        return None

    current = history[-1]
    window = history[-config.window :]
    sample_size = len(window)

    percentile: Decimal | None = None
    state: VolatilityState | None = None
    if sample_size >= config.min_samples:
        percentile = percentile_rank(window, current)
        state = classify_percentile(percentile, config)

    return VolatilityAssessment(
        atr=current,
        percentile=percentile,
        state=state,
        window=config.window,
        sample_size=sample_size,
        algorithm_version=_VERSION,
    )
