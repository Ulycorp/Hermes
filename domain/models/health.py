"""Contrat de sante d'un service (PLAN section 18)."""

from pydantic import BaseModel, ConfigDict, Field

from domain.clock import utc_now
from domain.enums import Environment, HealthState, TradingMode, TradingStatus
from domain.models.common import SCHEMA_VERSION, SemVer, UtcDatetime


class ComponentHealth(BaseModel):
    """Etat d'une dependance verifiee par `/health/ready`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    state: HealthState
    detail: str | None = None
    latency_ms: float | None = Field(default=None, ge=0.0)


class HealthStatus(BaseModel):
    """Reponse des endpoints de sante.

    `trading_status` expose le verrou de securite demo (PLAN section 150) :
    un service peut etre techniquement `UP` tout en ayant le trading desactive.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: SemVer = SCHEMA_VERSION
    service: str
    state: HealthState
    version: str
    environment: Environment
    demo_mode: bool
    trading_mode: TradingMode
    trading_status: TradingStatus
    checked_at: UtcDatetime = Field(default_factory=utc_now)
    components: list[ComponentHealth] = Field(default_factory=list)

    @property
    def is_ready(self) -> bool:
        """Un service `DOWN` n'est pas pret ; `DEGRADED` reste servable."""
        return self.state is not HealthState.DOWN
