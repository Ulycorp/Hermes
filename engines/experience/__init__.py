"""Experience Retrieval : filtres structures et statistiques (PLAN §105-108).

Aucune similarite semantique : MASTER section 47 interdit de remplacer les
statistiques structurees par elle.

L'enrichissement day trading y ajoute les statistiques **segmentees** (plan
§16.4 et §17.4), l'ablation hors production (§16.5 et §16.6) et la revue
hebdomadaire (§17.5). Tout y obeit a la meme regle qu'au premier jour :
`None` sur echantillon vide, jamais zero.
"""

from engines.experience.ablation import (
    RANDOM_ENTRY_ARM,
    TECHNICAL_CHAIN_ARM,
    ArmComparison,
    ConfirmationAbResult,
    MissedTradeCount,
    compare_arms,
    confirmation_ab_test,
    draw_random_entries,
    random_entry_ablation,
)
from engines.experience.features import extract_features, with_routine_context
from engines.experience.segments import (
    MIN_SEGMENT_SAMPLE,
    UNKNOWN_SEGMENT,
    EquityPoint,
    IntervalEstimator,
    SegmentKey,
    by_pair,
    by_session,
    by_setup,
    by_weekday,
    expectancy_by,
    first_vs_second_trade,
    is_cuttable,
    m15_confirmation_effect,
    quality_score_drift,
    rolling_win_rate,
    segment_index,
    segment_statistics,
    time_under_high,
    ulcer_index,
)
from engines.experience.statistics import matches, max_drawdown_r, summarize
from engines.experience.weekly import brier_score, build_weekly_review, cuttable_segments

__all__ = [
    "MIN_SEGMENT_SAMPLE",
    "RANDOM_ENTRY_ARM",
    "TECHNICAL_CHAIN_ARM",
    "UNKNOWN_SEGMENT",
    "ArmComparison",
    "ConfirmationAbResult",
    "EquityPoint",
    "IntervalEstimator",
    "MissedTradeCount",
    "SegmentKey",
    "brier_score",
    "build_weekly_review",
    "by_pair",
    "by_session",
    "by_setup",
    "by_weekday",
    "compare_arms",
    "confirmation_ab_test",
    "cuttable_segments",
    "draw_random_entries",
    "expectancy_by",
    "extract_features",
    "first_vs_second_trade",
    "is_cuttable",
    "m15_confirmation_effect",
    "matches",
    "max_drawdown_r",
    "quality_score_drift",
    "random_entry_ablation",
    "rolling_win_rate",
    "segment_index",
    "segment_statistics",
    "summarize",
    "time_under_high",
    "ulcer_index",
    "with_routine_context",
]
