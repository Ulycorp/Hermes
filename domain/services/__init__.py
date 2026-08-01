"""Services de domaine : logique metier pure, sans infrastructure.

Ces modules ne font aucune entree/sortie et ne dependent d'aucune couche
technique. Ils sont partages par plusieurs composants — le module
`approval` est utilise par le Risk Engine (emission) et par l'Execution
Gateway (verification).
"""

from domain.services.approval import (
    SIGNATURE_FORMAT,
    ApprovalError,
    issue_approval,
    sign_payload,
    verify_approval,
    verify_binding,
    verify_not_expired,
    verify_signature,
)

__all__ = [
    "SIGNATURE_FORMAT",
    "ApprovalError",
    "issue_approval",
    "sign_payload",
    "verify_approval",
    "verify_binding",
    "verify_not_expired",
    "verify_signature",
]
