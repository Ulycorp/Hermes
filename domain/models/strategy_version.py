"""Version de strategie (MASTER section 20).

Une version de strategie lie une regle metier a un document source horodate
et hache. Hermes ne peut jamais modifier une strategie de production : toute
evolution passe par le pipeline lecons -> backtest -> walk-forward -> demo ->
approbation -> nouvelle version.
"""

from pydantic import ConfigDict, Field

from domain.enums import StrategyArea, StrategyVersionStatus
from domain.models.common import DomainEntity, SemVer, Sha256Hex, UtcDatetime


class StrategyVersion(DomainEntity):
    """Version publiee d'un document de strategie.

    `document_sha256` permet de prouver a posteriori quelles regles exactes
    etaient en vigueur lors d'une decision (phase 0, etape 0.1).
    """

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    area: StrategyArea
    strategy_version: SemVer
    document_path: str = Field(min_length=1)
    document_sha256: Sha256Hex
    status: StrategyVersionStatus = StrategyVersionStatus.DRAFT
    effective_from: UtcDatetime
    notes: str | None = None
