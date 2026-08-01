"""Erreurs des outils MCP.

Un outil ne renvoie jamais une trace Python a l'appelant : il renvoie un code
stable, reutilisable dans les logs, les tests et le dashboard — meme
discipline que les codes de refus `RISK-xxx` / `EXEC-xxx`.

Deux principes de securite :

- **aucune donnee inventee** : quand une source n'existe pas, l'outil echoue
  bruyamment (`SOURCE_UNAVAILABLE`) au lieu de renvoyer une valeur plausible.
  Un LLM ne peut pas distinguer une donnee fabriquee d'une donnee reelle ;
- **aucun detail technique expose** : les messages des pilotes contiennent la
  DSN, mot de passe inclus (MASTER section 23). Seul le *type* d'exception
  remonte, comme dans les sondes de sante.
"""

from enum import StrEnum
from typing import Any


class ToolErrorCode(StrEnum):
    """Codes d'erreur stables des outils MCP."""

    #: L'outil n'existe pas sur ce serveur.
    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    #: Le role n'a pas le droit d'appeler cet outil (MASTER section 8).
    PERMISSION_DENIED = "PERMISSION_DENIED"
    #: Les arguments ne respectent pas le schema d'entree.
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"
    #: Le resultat ne respecte pas le schema de sortie (defaut interne).
    INVALID_RESULT = "INVALID_RESULT"
    #: L'objet demande n'existe pas (paire inconnue, ordre absent...).
    NOT_FOUND = "NOT_FOUND"
    #: Aucune source n'alimente cette capacite : ne rien inventer.
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
    #: Une dependance (base, broker) n'a pas repondu.
    DEPENDENCY_UNAVAILABLE = "DEPENDENCY_UNAVAILABLE"
    #: La couche appelee a refuse explicitement (broker, Risk Engine).
    UPSTREAM_REJECTED = "UPSTREAM_REJECTED"


class ToolError(Exception):
    """Echec d'un appel d'outil, porteur d'un code stable."""

    def __init__(
        self,
        code: ToolErrorCode,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(f"{code.value}: {message}")
        self.code = code
        self.message = message
        self.details = details or {}

    def to_payload(self) -> dict[str, Any]:
        """Representation transmissible a l'appelant."""
        payload: dict[str, Any] = {"code": self.code.value, "message": self.message}
        if self.details:
            payload["details"] = self.details
        return payload


def source_unavailable(capability: str, *, reason: str) -> ToolError:
    """Raccourci : la capacite n'a aucune source configuree.

    Utilise partout ou une donnee reelle manque (macro, spread, fills). Le
    refus est explicite et audite plutot que comble par une valeur inventee.
    """
    return ToolError(
        ToolErrorCode.SOURCE_UNAVAILABLE,
        f"aucune source configuree pour {capability}",
        details={"capability": capability, "reason": reason},
    )
