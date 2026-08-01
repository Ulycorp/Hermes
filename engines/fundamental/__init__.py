"""Moteur fondamental enrichi (plan etape 6).

Priorite de decision intraday, dans cet ordre (section 6.1) :

    driver du jour > score evenementiel > score tactique > delta des scores
    > biais de fond (veto) > pricing gap > reaction reelle du marche

Tout est deterministe et pur : aucune base, aucun LLM, aucun etat global,
aucune horloge murale. Le moteur calcule, classe, compare et signale ; il ne
decide jamais. Le driver est **propose**, le biais de fond ne sait que freiner,
et la confiance transmise au Risk Engine est toujours calibree.
"""

from engines.fundamental.bias import (
    currency_direction,
    evaluate_pair_veto,
    evaluate_veto,
    is_opposed,
    risk_cap_pct,
    strength_rank,
    veto_refusal,
)
from engines.fundamental.calibration import (
    brier_score,
    calibration_gap,
    compress_confidence,
)
from engines.fundamental.china import CHINA_LINKED_CURRENCIES, assess_china_context
from engines.fundamental.commodity import (
    OIL_CURRENCY,
    OIL_PAIR,
    OIL_SYMBOL,
    assess_oil_context,
)
from engines.fundamental.config import (
    DEFAULT_FUNDAMENTAL_CONFIG,
    RISK_CURRENCIES,
    SAFE_HAVEN_CURRENCIES,
    TIER_1_PAIRS,
    TIER_2_PAIRS,
    FundamentalEngineConfig,
)
from engines.fundamental.driver import (
    DriverCandidate,
    DriverInputs,
    FundamentalDriverEngine,
)
from engines.fundamental.liquidity import (
    is_tradable,
    liquidity_refusal,
    pairs_involving,
    tier_of,
)
from engines.fundamental.pricing_gap import (
    evaluate_pricing_gap,
    no_edge_reason,
    relative_gap_bp,
)
from engines.fundamental.safe_haven import (
    assess_safe_haven,
    bias_for,
    dollar_smile_applies,
    dollar_smile_bias,
    expected_reactions,
)
from engines.fundamental.scores import (
    apply_decay,
    decay,
    delta,
    effective_score,
    elapsed_hours,
    is_stale_information,
    pair_event_score,
    pair_score,
    pair_score_delta,
    pair_tactical_score,
    with_deltas,
)
from engines.fundamental.triangulation import (
    NOT_APPLICABLE_DETAIL,
    expected_leg_directions,
    legs_of,
    triangulate,
    triangulation_refusal,
)
from engines.fundamental.versions import (
    ALGORITHM_VERSIONS,
    FUNDAMENTAL_ENGINE_VERSION,
    algorithm_version,
)

__all__ = [
    "ALGORITHM_VERSIONS",
    "CHINA_LINKED_CURRENCIES",
    "DEFAULT_FUNDAMENTAL_CONFIG",
    "FUNDAMENTAL_ENGINE_VERSION",
    "NOT_APPLICABLE_DETAIL",
    "OIL_CURRENCY",
    "OIL_PAIR",
    "OIL_SYMBOL",
    "RISK_CURRENCIES",
    "SAFE_HAVEN_CURRENCIES",
    "TIER_1_PAIRS",
    "TIER_2_PAIRS",
    "DriverCandidate",
    "DriverInputs",
    "FundamentalDriverEngine",
    "FundamentalEngineConfig",
    "algorithm_version",
    "apply_decay",
    "assess_china_context",
    "assess_oil_context",
    "assess_safe_haven",
    "bias_for",
    "brier_score",
    "calibration_gap",
    "compress_confidence",
    "currency_direction",
    "decay",
    "delta",
    "dollar_smile_applies",
    "dollar_smile_bias",
    "effective_score",
    "elapsed_hours",
    "evaluate_pair_veto",
    "evaluate_pricing_gap",
    "evaluate_veto",
    "expected_leg_directions",
    "expected_reactions",
    "is_opposed",
    "is_stale_information",
    "is_tradable",
    "legs_of",
    "liquidity_refusal",
    "no_edge_reason",
    "pair_event_score",
    "pair_score",
    "pair_score_delta",
    "pair_tactical_score",
    "pairs_involving",
    "relative_gap_bp",
    "risk_cap_pct",
    "strength_rank",
    "tier_of",
    "triangulate",
    "triangulation_refusal",
    "veto_refusal",
    "with_deltas",
]
