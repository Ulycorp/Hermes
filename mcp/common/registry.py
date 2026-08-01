"""Declaration statique des outils MCP.

Un `ToolSpec` decrit un outil **sans le brancher** : nom, serveur, schemas
d'entree/sortie, niveau d'acces et roles autorises. Cette separation est
volontaire — le catalogue complet doit pouvoir etre lu, exporte et audite
sans base de donnees, sans broker et sans le moindre effet de bord
(`scripts/export_mcp_catalogue.py`).

Les permissions vivent dans la declaration, pas dans une table separee : il
n'existe donc aucun moyen de declarer un outil sans declarer qui peut
l'appeler.
"""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from mcp.common.permissions import WRITE_ALLOWED_ROLES, AccessLevel, Role


@dataclass(frozen=True)
class ToolSpec:
    """Contrat statique d'un outil expose par un serveur MCP."""

    name: str
    server: str
    description: str
    access: AccessLevel
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    allowed_roles: frozenset[Role]

    def __post_init__(self) -> None:
        """Verrouille la regle d'ecriture des la construction.

        MASTER section 8.6 : « les outils d'ecriture ne doivent etre
        accessibles qu'a l'Execution Gateway, jamais directement aux
        analystes ». Une permission fautive casse a l'import du module, pas
        au premier appel en production.
        """
        if not self.name or not self.server or not self.description:
            msg = "un outil MCP declare un nom, un serveur et une description"
            raise ValueError(msg)
        if not self.allowed_roles:
            msg = f"outil {self.qualified_name} sans role autorise : outil mort"
            raise ValueError(msg)
        if self.access is AccessLevel.WRITE:
            illegal = self.allowed_roles - WRITE_ALLOWED_ROLES
            if illegal:
                names = ", ".join(sorted(role.value for role in illegal))
                msg = (
                    f"outil d'ecriture {self.qualified_name} accorde a {names} : "
                    "seul l'Execution Gateway ecrit chez le broker (MASTER section 8.6)"
                )
                raise ValueError(msg)

    @property
    def qualified_name(self) -> str:
        """`serveur.outil` — les noms ne sont uniques que par serveur.

        `get_positions` existe a la fois sur `portfolio` (vue interne) et sur
        `broker-read` (verite du broker) : les confondre reviendrait a
        confondre l'etat local et l'etat broker, ce que la reconciliation
        existe precisement pour distinguer.
        """
        return f"{self.server}.{self.name}"

    def is_allowed(self, role: Role) -> bool:
        return role in self.allowed_roles


class ToolRegistry:
    """Index des outils d'un ou plusieurs serveurs."""

    def __init__(self, specs: Iterable[ToolSpec]) -> None:
        index: dict[tuple[str, str], ToolSpec] = {}
        for spec in specs:
            key = (spec.server, spec.name)
            if key in index:
                msg = f"outil declare deux fois : {spec.qualified_name}"
                raise ValueError(msg)
            index[key] = spec
        self._index = index

    def __len__(self) -> int:
        return len(self._index)

    def __iter__(self) -> Iterator[ToolSpec]:
        return iter(sorted(self._index.values(), key=lambda spec: spec.qualified_name))

    def get(self, server: str, name: str) -> ToolSpec | None:
        return self._index.get((server, name))

    def for_server(self, server: str) -> tuple[ToolSpec, ...]:
        return tuple(spec for spec in self if spec.server == server)

    def visible_to(self, role: Role) -> tuple[ToolSpec, ...]:
        """Outils qu'un role peut voir **et** appeler.

        La visibilite et le droit d'appel sont la meme chose : un analyste ne
        doit pas apprendre l'existence d'un outil d'ecriture broker.
        """
        return tuple(spec for spec in self if spec.is_allowed(role))

    def describe(self) -> list[dict[str, Any]]:
        """Vue serialisable du catalogue (export, audit, dashboard)."""
        return [
            {
                "server": spec.server,
                "name": spec.name,
                "qualified_name": spec.qualified_name,
                "description": spec.description,
                "access": spec.access.value,
                "allowed_roles": sorted(role.value for role in spec.allowed_roles),
                "input_schema": spec.input_model.model_json_schema(),
                "output_schema": spec.output_model.model_json_schema(),
            }
            for spec in self
        ]
