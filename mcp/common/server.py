"""Ossature commune des serveurs MCP.

Un serveur = un domaine + un catalogue statique + des handlers. Toute la
mecanique transverse (permissions, validation, timeout, journal, metriques)
vit ici et n'est jamais reimplementee par serveur — meme principe que
`apps/common/app_factory.py` pour les services HTTP.

Ordre de controle d'un appel, dans cet ordre exact :

    1. l'outil existe-t-il sur ce serveur      -> UNKNOWN_TOOL
    2. le role a-t-il le droit de l'appeler    -> PERMISSION_DENIED
    3. les arguments valident-ils le schema    -> INVALID_ARGUMENTS
    4. execution du handler, sous timeout      -> DEPENDENCY_UNAVAILABLE
    5. le resultat valide-t-il le schema       -> INVALID_RESULT

Le controle de permission passe **avant** la validation des arguments : un
appel interdit ne doit jamais atteindre le handler, ni meme faire analyser sa
charge utile. Un refus est un evenement d'audit, journalise en WARNING.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from pydantic import BaseModel, ValidationError

from infrastructure.logging import get_logger
from infrastructure.metrics import mcp_tool_calls_total, mcp_tool_duration_seconds
from mcp.common.errors import ToolError, ToolErrorCode
from mcp.common.permissions import Role
from mcp.common.registry import ToolRegistry, ToolSpec

_logger = get_logger("mcp.server")

#: Un handler recoit le modele d'entree valide et rend le modele de sortie.
Handler = Callable[[Any], Awaitable[BaseModel]]

#: Duree maximale d'un appel d'outil. Un agent bloque est un agent qui ne
#: repond pas a Hermes : mieux vaut une erreur nette qu'une attente infinie
#: (PLAN section 144 : « timeouts »).
DEFAULT_TIMEOUT_SECONDS = 15.0


class MCPServer:
    """Serveur MCP d'un domaine."""

    def __init__(
        self,
        name: str,
        specs: tuple[ToolSpec, ...],
        handlers: Mapping[str, Handler],
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        declared = {spec.name for spec in specs}
        wired = set(handlers)
        if declared != wired:
            missing = ", ".join(sorted(declared - wired)) or "-"
            extra = ", ".join(sorted(wired - declared)) or "-"
            msg = (
                f"serveur {name} : catalogue et handlers desynchronises "
                f"(sans handler : {missing} ; non declares : {extra})"
            )
            raise ValueError(msg)
        for spec in specs:
            if spec.server != name:
                msg = f"outil {spec.qualified_name} declare hors du serveur {name}"
                raise ValueError(msg)

        self._name = name
        self._registry = ToolRegistry(specs)
        self._handlers = dict(handlers)
        self._timeout = timeout_seconds

    @property
    def name(self) -> str:
        return self._name

    @property
    def registry(self) -> ToolRegistry:
        return self._registry

    def list_tools(self, role: Role) -> tuple[ToolSpec, ...]:
        """Outils visibles par ce role — jamais les autres."""
        return self._registry.visible_to(role)

    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
        *,
        role: Role,
    ) -> BaseModel:
        """Execute un outil pour un role donne.

        Raises:
            ToolError: toujours ; aucune exception technique ne fuit vers
                l'appelant (une trace de pilote contient la DSN).
        """
        started = time.perf_counter()
        spec = self._registry.get(self._name, name)
        if spec is None:
            self._record(name, role, "INVALID", started)
            raise ToolError(
                ToolErrorCode.UNKNOWN_TOOL,
                f"outil inconnu sur {self._name} : {name}",
                details={"server": self._name, "tool": name},
            )

        if not spec.is_allowed(role):
            self._record(name, role, "DENIED", started)
            _logger.warning(
                "appel d'outil MCP refuse",
                server=self._name,
                tool=name,
                role=role.value,
                access=spec.access.value,
            )
            raise ToolError(
                ToolErrorCode.PERMISSION_DENIED,
                f"{role.value} n'a pas acces a {spec.qualified_name}",
                details={"tool": spec.qualified_name, "role": role.value},
            )

        try:
            payload = spec.input_model.model_validate(dict(arguments or {}))
        except ValidationError as exc:
            self._record(name, role, "INVALID", started)
            raise ToolError(
                ToolErrorCode.INVALID_ARGUMENTS,
                f"arguments invalides pour {spec.qualified_name}",
                details={"errors": exc.errors(include_url=False)},
            ) from exc

        result = await self._dispatch(spec, payload, role=role, started=started)

        if not isinstance(result, spec.output_model):
            self._record(name, role, "ERROR", started)
            msg = f"{spec.qualified_name} a rendu {type(result).__name__}"
            _logger.error("resultat d'outil MCP hors contrat", server=self._name, tool=name)
            raise ToolError(ToolErrorCode.INVALID_RESULT, msg)

        self._record(name, role, "OK", started)
        return result

    async def _dispatch(
        self,
        spec: ToolSpec,
        payload: BaseModel,
        *,
        role: Role,
        started: float,
    ) -> BaseModel:
        """Execute le handler sous timeout, sans laisser fuir de detail technique."""
        handler = self._handlers[spec.name]
        try:
            async with asyncio.timeout(self._timeout):
                return await handler(payload)
        except ToolError:
            # Refus metier deja qualifie par le handler : il remonte tel quel.
            self._record(spec.name, role, "ERROR", started)
            raise
        except TimeoutError as exc:
            self._record(spec.name, role, "ERROR", started)
            _logger.error(
                "outil MCP expire", server=self._name, tool=spec.name, timeout=self._timeout
            )
            raise ToolError(
                ToolErrorCode.DEPENDENCY_UNAVAILABLE,
                f"{spec.qualified_name} n'a pas repondu en {self._timeout}s",
                details={"timeout_seconds": self._timeout},
            ) from exc
        except Exception as exc:
            # Capture large volontaire : les pilotes levent hors des
            # hierarchies attendues (lecon de la phase 1). Seul le **type**
            # est expose — les messages contiennent la DSN (MASTER section 23).
            self._record(spec.name, role, "ERROR", started)
            _logger.error(
                "dependance d'outil MCP indisponible",
                server=self._name,
                tool=spec.name,
                error_type=type(exc).__name__,
            )
            raise ToolError(
                ToolErrorCode.DEPENDENCY_UNAVAILABLE,
                f"{spec.qualified_name}: {type(exc).__name__}",
            ) from exc

    def _record(self, tool: str, role: Role, outcome: str, started: float) -> None:
        mcp_tool_calls_total.labels(
            server=self._name, tool=tool, role=role.value, outcome=outcome
        ).inc()
        mcp_tool_duration_seconds.labels(server=self._name, tool=tool).observe(
            time.perf_counter() - started
        )
