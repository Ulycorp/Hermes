"""Flat Manager : fermeture obligatoire de fin de journee (plan etape 14).

Reconcilier, annuler, fermer via Risk Engine puis Gateway, verifier, alerter,
engager le kill switch en cas d'echec.
"""

from apps.flat_manager.manager import (
    SOURCE,
    FlatManager,
    FlatManagerConfig,
    PendingOrderCanceller,
)

__all__ = [
    "SOURCE",
    "FlatManager",
    "FlatManagerConfig",
    "PendingOrderCanceller",
]
