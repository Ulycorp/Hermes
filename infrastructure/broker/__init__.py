"""Adaptateurs broker.

`BrokerAdapter` est l'unique frontiere entre le systeme et un broker
(PLAN section 9). Le connecteur demo reel attend l'audit de la phase 0
(backlog P0-004) : aucune API broker n'est supposee ici.
"""

from infrastructure.broker.adapter import BrokerAdapter
from infrastructure.broker.errors import (
    BrokerError,
    BrokerUnavailable,
    DuplicateClientOrderId,
    OrderRejected,
    UnknownOrder,
    UnknownPosition,
)
from infrastructure.broker.mock import MockBroker, MockBrokerConfig

__all__ = [
    "BrokerAdapter",
    "BrokerError",
    "BrokerUnavailable",
    "DuplicateClientOrderId",
    "MockBroker",
    "MockBrokerConfig",
    "OrderRejected",
    "UnknownOrder",
    "UnknownPosition",
]
