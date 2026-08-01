"""Interface broker abstraite (PLAN section 9, etape 0.4).

    « Le reste du systeme ne depend jamais directement de l'API native du
      broker. »

La liste de methodes est celle du document, ni plus ni moins. Tout broker
concret (mock aujourd'hui, demo reel apres l'audit de la phase 0) implemente
ce protocole ; aucun service metier ne connait autre chose.

**Le connecteur demo reel n'existe pas** : il attend
`docs/architecture/broker-audit.md` (backlog P0-004). Interdiction formelle
de coder contre une API broker supposee (MASTER section 53, regle 1).
"""

from typing import Protocol

from domain.enums import BrokerEnvironment
from domain.models import (
    BrokerAccount,
    BrokerOrder,
    BrokerOrderRequest,
    BrokerPosition,
    Price,
)


class BrokerAdapter(Protocol):
    """Contrat unique entre le systeme et un broker.

    Toutes les methodes peuvent lever `BrokerUnavailable` (issue inconnue,
    ne jamais rejouer) ou `OrderRejected` (refus explicite, rejeu sur).
    """

    @property
    def name(self) -> str:
        """Identifiant de provenance, journalise avec chaque operation."""
        ...

    @property
    def environment(self) -> BrokerEnvironment:
        """DEMO ou LIVE. Verifie au demarrage (PLAN section 150)."""
        ...

    # -- Lecture ---------------------------------------------------------

    async def get_account(self) -> BrokerAccount: ...

    async def get_positions(self) -> list[BrokerPosition]:
        """Positions **ouvertes** telles que le broker les declare."""
        ...

    async def get_orders(self) -> list[BrokerOrder]:
        """Ordres actifs (non terminaux) tels que le broker les declare."""
        ...

    # -- Ecriture : reservee a l'Execution Gateway (MASTER section 22) ----

    async def place_order(self, request: BrokerOrderRequest) -> BrokerOrder:
        """Place un ordre. `client_order_id` porte l'idempotence."""
        ...

    async def cancel_order(self, broker_order_id: str) -> BrokerOrder: ...

    async def modify_stop(self, broker_position_id: str, stop: Price) -> BrokerPosition: ...

    async def modify_target(self, broker_position_id: str, target: Price) -> BrokerPosition: ...

    async def close_position(self, broker_position_id: str) -> BrokerPosition: ...
