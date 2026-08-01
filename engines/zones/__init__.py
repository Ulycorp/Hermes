"""Zone Engine : construction deterministe des zones multi-timeframes.

Module explicite exige par MASTER section 12. Comme le Technical Engine :
aucun LLM, aucune horloge murale, aucun etat cache — memes bougies + meme
configuration = meme carte de zones.
"""

from engines.zones.builder import build_zone, resolve_status, scan_interactions, zone_identifier
from engines.zones.clustering import cluster_levels
from engines.zones.config import (
    DEFAULT_CONFIG,
    BoundsConfig,
    ClusterConfig,
    InteractionConfig,
    LevelConfig,
    LifecycleConfig,
    ScoringConfig,
    ZoneEngineConfig,
)
from engines.zones.confluence import link_confluences, overlap_ratio
from engines.zones.engine import build_zone_map
from engines.zones.levels import extract_levels
from engines.zones.obstacles import find_obstacles
from engines.zones.scoring import score_zone
from engines.zones.versions import ALGORITHM_VERSIONS, ZONE_ENGINE_VERSION

__all__ = [
    "ALGORITHM_VERSIONS",
    "DEFAULT_CONFIG",
    "ZONE_ENGINE_VERSION",
    "BoundsConfig",
    "ClusterConfig",
    "InteractionConfig",
    "LevelConfig",
    "LifecycleConfig",
    "ScoringConfig",
    "ZoneEngineConfig",
    "build_zone",
    "build_zone_map",
    "cluster_levels",
    "extract_levels",
    "find_obstacles",
    "link_confluences",
    "overlap_ratio",
    "resolve_status",
    "scan_interactions",
    "score_zone",
    "zone_identifier",
]
