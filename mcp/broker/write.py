"""Broker MCP — ecriture (MASTER section 8.6, PLAN section 73).

    « Les outils d'ecriture ne doivent etre accessibles qu'a l'Execution
      Gateway, jamais directement aux analystes. » (MASTER section 8.6)
    « Le write est reserve au Gateway. » (PLAN section 73)

Place dans la chaine (MASTER section 9) :

    Hermes -> Risk Engine -> jeton -> **Execution Gateway** -> Broker MCP write

Ce serveur est le dernier maillon, pas le controleur. **Il ne verifie aucun
jeton d'approbation** : cette verification appartient a l'Execution Gateway,
qui la fait avant d'arriver ici (EXEC-001 a EXEC-006). Le placer ici en
double creerait deux implementations de la meme regle de securite, donc deux
occasions de diverger.

Trois verrous propres a ce serveur, verifies a la construction **et** a
chaque appel :

- `EXECUTION_GATEWAY` est le seul role admissible. Ce n'est pas un choix de
  configuration : `ToolSpec` refuse a la construction tout outil d'ecriture
  accorde a un autre role (`mcp/common/registry.py`) ;
- l'environnement broker doit etre `DEMO` (EXEC-019, MASTER section 1.5) ;
- le mode operationnel doit autoriser l'ecriture : `OBSERVE` et `SHADOW`
  n'emettent jamais d'ordre (EXEC-010, FONCTIONNEMENT section 42).
"""

from pydantic import BaseModel

from domain.enums import BrokerEnvironment
from domain.models import BrokerOrder, BrokerPosition
from infrastructure.broker import BrokerAdapter, BrokerError
from infrastructure.config import Settings
from infrastructure.logging import get_logger
from mcp.broker.models import (
    CancelOrderCommand,
    ClosePositionCommand,
    ModifyStopCommand,
    ModifyTargetCommand,
    PlaceOrderCommand,
)
from mcp.common import AccessLevel, Handler, MCPServer, Role, ToolError, ToolErrorCode, ToolSpec

_logger = get_logger("mcp.broker-write")

SERVER_NAME = "broker-write"

#: Unique role admissible. Toute autre valeur ferait echouer `ToolSpec`.
_GATEWAY_ONLY: frozenset[Role] = frozenset({Role.EXECUTION_GATEWAY})


def _tool(
    name: str,
    description: str,
    input_model: type[BaseModel],
    output_model: type[BaseModel],
) -> ToolSpec:
    return ToolSpec(
        name=name,
        server=SERVER_NAME,
        description=description,
        access=AccessLevel.WRITE,
        input_model=input_model,
        output_model=output_model,
        allowed_roles=_GATEWAY_ONLY,
    )


TOOLS: tuple[ToolSpec, ...] = (
    _tool("place_order", "Place un ordre chez le broker.", PlaceOrderCommand, BrokerOrder),
    _tool("cancel_order", "Annule un ordre non execute.", CancelOrderCommand, BrokerOrder),
    _tool("modify_stop", "Deplace le stop d'une position.", ModifyStopCommand, BrokerPosition),
    _tool(
        "modify_target", "Deplace l'objectif d'une position.", ModifyTargetCommand, BrokerPosition
    ),
    _tool("close_position", "Ferme une position.", ClosePositionCommand, BrokerPosition),
)


class BrokerWriteRefused(Exception):
    """Le serveur d'ecriture ne peut pas etre construit dans ce contexte."""


def build_broker_write_server(broker: BrokerAdapter, *, settings: Settings) -> MCPServer:
    """Assemble le serveur d'ecriture, sous conditions de securite.

    Raises:
        BrokerWriteRefused: si l'environnement broker n'est pas DEMO. Un
            serveur d'ecriture pointe sur un compte reel ne doit pas exister,
            pas meme desactive (MASTER section 1.5).
    """
    if broker.environment is not BrokerEnvironment.DEMO:
        msg = (
            f"environnement broker {broker.environment.value} : le serveur d'ecriture "
            "n'existe qu'en DEMO (EXEC-019, MASTER section 1.5)"
        )
        _logger.critical("BROKER_WRITE_REFUSED", environment=broker.environment.value)
        raise BrokerWriteRefused(msg)

    def _require_write_mode(tool: str) -> None:
        """Le mode operationnel autorise-t-il une ecriture, maintenant."""
        if not settings.trading_mode.allows_broker_writes:
            _logger.warning(
                "ecriture broker refusee par le mode operationnel",
                tool=tool,
                trading_mode=settings.trading_mode.value,
            )
            raise ToolError(
                ToolErrorCode.PERMISSION_DENIED,
                f"WRITES_NOT_ALLOWED: mode {settings.trading_mode.value} (EXEC-010)",
                details={"trading_mode": settings.trading_mode.value},
            )

    def _upstream(tool: str, exc: BrokerError) -> ToolError:
        _logger.error("refus broker", tool=tool, error_type=type(exc).__name__)
        return ToolError(
            ToolErrorCode.UPSTREAM_REJECTED,
            f"{tool}: {type(exc).__name__}",
            details={"broker": broker.name},
        )

    async def place_order(args: PlaceOrderCommand) -> BrokerOrder:
        _require_write_mode("place_order")
        try:
            return await broker.place_order(args.request)
        except BrokerError as exc:
            raise _upstream("place_order", exc) from exc

    async def cancel_order(args: CancelOrderCommand) -> BrokerOrder:
        _require_write_mode("cancel_order")
        try:
            return await broker.cancel_order(args.broker_order_id)
        except BrokerError as exc:
            raise _upstream("cancel_order", exc) from exc

    async def modify_stop(args: ModifyStopCommand) -> BrokerPosition:
        _require_write_mode("modify_stop")
        try:
            return await broker.modify_stop(args.broker_position_id, args.stop)
        except BrokerError as exc:
            raise _upstream("modify_stop", exc) from exc

    async def modify_target(args: ModifyTargetCommand) -> BrokerPosition:
        _require_write_mode("modify_target")
        try:
            return await broker.modify_target(args.broker_position_id, args.target)
        except BrokerError as exc:
            raise _upstream("modify_target", exc) from exc

    async def close_position(args: ClosePositionCommand) -> BrokerPosition:
        _require_write_mode("close_position")
        try:
            return await broker.close_position(args.broker_position_id)
        except BrokerError as exc:
            raise _upstream("close_position", exc) from exc

    handlers: dict[str, Handler] = {
        "place_order": place_order,
        "cancel_order": cancel_order,
        "modify_stop": modify_stop,
        "modify_target": modify_target,
        "close_position": close_position,
    }
    return MCPServer(SERVER_NAME, TOOLS, handlers)
