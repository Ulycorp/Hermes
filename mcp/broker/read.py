"""Broker MCP — lecture (MASTER section 8.6, PLAN section 73).

    « Separer eventuellement broker-read et broker-write. Les analystes n'ont
      acces qu'au read. » (PLAN section 73)

La separation est faite, et elle est **structurelle** : ce serveur recoit un
`BrokerReadPort`, un protocole depourvu de `place_order`, `cancel_order`,
`modify_stop`, `modify_target` et `close_position`. Meme en modifiant les
permissions, il n'aurait rien a appeler pour ecrire.

Ce serveur rend la verite **du broker**. Le Portfolio MCP rend celle du
systeme. L'ecart entre les deux est precisement ce que la reconciliation
detecte (PLAN section 65) : les deux vues restent donc distinctes.

`get_fills` est declare — MASTER section 8.6 le nomme — mais le
`BrokerAdapter` fige en phase 5 n'expose aucune capacite de fills, et
inventer une API broker est interdit (MASTER section 53, regle 1). L'outil
repond `SOURCE_UNAVAILABLE` jusqu'a l'audit broker (P0-004).
"""

from pydantic import BaseModel

from domain.clock import utc_now
from domain.models import BrokerAccount
from mcp.broker.models import (
    BrokerOrderList,
    BrokerPositionList,
    EmptyQuery,
    FillList,
)
from mcp.common import AccessLevel, Handler, MCPServer, Role, ToolSpec, source_unavailable
from mcp.common.ports import BrokerReadPort

SERVER_NAME = "broker-read"

#: Lecture broker : Hermes pour l'equity, le Portfolio Agent et la relecture
#: pour l'analyse, l'Execution Gateway pour la reconciliation. Ni le
#: Fundamental Agent ni le Technical Agent n'en ont l'usage.
_READERS: frozenset[Role] = frozenset(
    {
        Role.HERMES,
        Role.PORTFOLIO_AGENT,
        Role.REVIEW_AGENT,
        Role.EXECUTION_GATEWAY,
    }
)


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
        access=AccessLevel.READ,
        input_model=input_model,
        output_model=output_model,
        allowed_roles=_READERS,
    )


TOOLS: tuple[ToolSpec, ...] = (
    _tool(
        "get_account",
        "Compte broker : solde, equity, positions ouvertes.",
        EmptyQuery,
        BrokerAccount,
    ),
    _tool(
        "get_positions",
        "Positions ouvertes telles que le broker les declare (verite de reference).",
        EmptyQuery,
        BrokerPositionList,
    ),
    _tool(
        "get_orders",
        "Ordres actifs tels que le broker les declare.",
        EmptyQuery,
        BrokerOrderList,
    ),
    _tool(
        "get_fills",
        "Executions declarees par le broker. Le BrokerAdapter n'expose pas cette capacite.",
        EmptyQuery,
        FillList,
    ),
)


def build_broker_read_server(broker: BrokerReadPort) -> MCPServer:
    """Assemble le serveur de lecture au-dessus d'un port broker sans ecriture."""

    async def get_account(args: EmptyQuery) -> BrokerAccount:
        return await broker.get_account()

    async def get_positions(args: EmptyQuery) -> BrokerPositionList:
        return BrokerPositionList(
            broker=broker.name,
            environment=broker.environment.value,
            as_of=utc_now(),
            positions=await broker.get_positions(),
        )

    async def get_orders(args: EmptyQuery) -> BrokerOrderList:
        return BrokerOrderList(
            broker=broker.name,
            environment=broker.environment.value,
            as_of=utc_now(),
            orders=await broker.get_orders(),
        )

    async def get_fills(args: EmptyQuery) -> FillList:
        raise source_unavailable(
            "fills broker",
            reason=(
                "le BrokerAdapter (PLAN section 9) n'expose pas de capacite de "
                "fills ; coder contre une API broker supposee est interdit "
                "(audit phase 0, P0-004)"
            ),
        )

    handlers: dict[str, Handler] = {
        "get_account": get_account,
        "get_positions": get_positions,
        "get_orders": get_orders,
        "get_fills": get_fills,
    }
    return MCPServer(SERVER_NAME, TOOLS, handlers)
