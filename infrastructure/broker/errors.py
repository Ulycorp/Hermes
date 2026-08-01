"""Erreurs broker, independantes de tout broker reel.

Aucun service metier ne doit attraper une exception native d'un SDK broker :
l'adaptateur traduit tout dans cette hierarchie (PLAN section 9).

Distinction structurante :

- `BrokerUnavailable` — **l'issue est inconnue**. L'ordre est peut-etre passe.
  Ne jamais rejouer : marquer pour reconciliation (PLAN sections 64-65).
- `OrderRejected` — le broker a explicitement refuse. Rien n'a ete cree, le
  rejeu serait sur.
"""


class BrokerError(Exception):
    """Base de toutes les erreurs broker."""


class BrokerUnavailable(BrokerError):
    """Broker injoignable ou reponse perdue : issue indeterminee.

    Declencheur de `BROKER_DISCONNECTED` (MASTER section 14) et interdiction
    absolue de retry aveugle.
    """


class OrderRejected(BrokerError):
    """Refus explicite du broker : aucun ordre n'a ete cree."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class DuplicateClientOrderId(BrokerError):
    """Le broker connait deja cet identifiant client.

    Preuve que l'idempotence a fonctionne cote broker (PLAN section 64).
    """


class UnknownOrder(BrokerError):
    """Identifiant d'ordre inconnu du broker."""


class UnknownPosition(BrokerError):
    """Identifiant de position inconnu du broker."""
