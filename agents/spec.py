"""Declaration statique d'un agent analyste (MASTER sections 4 et 43).

Un agent est **de la donnee**, pas du code : un role, une mission (fichier de
prompt), un contrat de sortie, un plafond de temps et de cout. La logique
d'execution vit dans `agents/runner.py`, unique pour tous.

Les garde-fous sont structurels, verifies a la construction :

- le role est un role **analyste** — jamais Hermes, jamais le Gateway. Un
  agent ne peut donc voir aucun outil d'ecriture broker, quelle que soit sa
  configuration (la matrice de la phase 6 le garantit) ;
- les serveurs MCP ne se declarent pas : ils **decoulent** du role via le
  catalogue. Il n'existe aucun champ a elargir par erreur ;
- la sortie est un `AnalystReport` : la distinction fact / inference /
  hypothesis est imposee par le schema (PLAN section 83).
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from domain.models.analysis import AnalystReport
from mcp.catalogue import CATALOGUE
from mcp.common import ANALYST_ROLES, AccessLevel, Role

#: Racine du depot (agents/ est a la racine).
REPO_ROOT: Final = Path(__file__).resolve().parent.parent


def servers_for(role: Role) -> tuple[str, ...]:
    """Serveurs MCP visibles par un role, derives du catalogue (phase 6)."""
    return tuple(sorted({spec.server for spec in CATALOGUE.visible_to(role)}))


@dataclass(frozen=True)
class AgentSpec:
    """Contrat statique d'un agent analyste."""

    name: str
    role: Role
    description: str
    #: Fichier de mission, relatif a la racine du depot.
    prompt_path: str
    output_model: type[AnalystReport]
    timeout_seconds: float = 120.0
    max_budget_usd: float = 1.0
    #: Sous-agents envisages (MASTER sections 5-6) — documentaire tant que la
    #: mesure de valeur n'existe pas (PLAN section 87 : mesurer, puis elaguer).
    planned_subagents: tuple[str, ...] = field(default=())

    def __post_init__(self) -> None:
        if self.role not in ANALYST_ROLES:
            msg = (
                f"agent {self.name} : role {self.role.value} n'est pas un analyste — "
                "un agent ne decide pas et n'execute pas (MASTER section 1.1)"
            )
            raise ValueError(msg)
        if not (REPO_ROOT / self.prompt_path).is_file():
            msg = f"agent {self.name} : mission introuvable ({self.prompt_path})"
            raise ValueError(msg)
        if self.timeout_seconds <= 0 or self.max_budget_usd <= 0:
            msg = f"agent {self.name} : timeout et budget doivent etre positifs (MASTER section 5)"
            raise ValueError(msg)
        writable = [
            spec.qualified_name
            for spec in CATALOGUE.visible_to(self.role)
            if spec.access is AccessLevel.WRITE
        ]
        if writable:  # pragma: no cover - impossible par construction de la phase 6
            msg = f"agent {self.name} : outils d'ecriture visibles : {writable}"
            raise ValueError(msg)

    @property
    def mcp_servers(self) -> tuple[str, ...]:
        """Serveurs accessibles — derives du role, jamais declares."""
        return servers_for(self.role)

    def mission(self) -> str:
        """Contenu du fichier de mission."""
        return (REPO_ROOT / self.prompt_path).read_text(encoding="utf-8")


__all__ = ["REPO_ROOT", "AgentSpec", "servers_for"]
