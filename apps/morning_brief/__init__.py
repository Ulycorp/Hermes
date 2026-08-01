"""Morning Brief : assemblage, verrou de watchlist et dependance (plan etape 7).

Le composeur assemble les neuf blocs de la section 7.2 ; le driver final et
la watchlist restent choisis par Hermes.
"""

from apps.morning_brief.composer import (
    BRIEF_BLOCKS,
    MorningBriefComposer,
    pairs_of,
)
from apps.morning_brief.dependency import require_brief_reference
from apps.morning_brief.watchlist import lock_watchlist, request_change

__all__ = [
    "BRIEF_BLOCKS",
    "MorningBriefComposer",
    "lock_watchlist",
    "pairs_of",
    "request_change",
    "require_brief_reference",
]
