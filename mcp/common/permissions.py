"""Roles et niveaux d'acces des outils MCP (MASTER section 8).

    « Implementer des MCP separes par domaine et principe du moindre
      privilege. »

Un role est une **identite d'appelant**, pas un utilisateur : Hermes, chacun
des agents analystes, le Watcher, l'Execution Gateway. La regle structurante
du systeme (invariant 1) est que tout agent est un *analyste* — il collecte,
calcule, critique, recommande. Aucun n'ecrit chez le broker.

Le seul role habilite a une ecriture broker est `EXECUTION_GATEWAY`
(MASTER section 8.6 et section 22). Cette contrainte n'est pas seulement
declarative : `ToolSpec` refuse a la construction toute permission qui
l'enfreindrait, donc une faute de frappe dans un catalogue casse a l'import.
"""

from enum import StrEnum


class Role(StrEnum):
    """Identites d'appelant reconnues par les serveurs MCP."""

    #: Le seul decideur metier (invariant 1).
    HERMES = "HERMES"
    FUNDAMENTAL_AGENT = "FUNDAMENTAL_AGENT"
    TECHNICAL_AGENT = "TECHNICAL_AGENT"
    PORTFOLIO_AGENT = "PORTFOLIO_AGENT"
    REVIEW_AGENT = "REVIEW_AGENT"
    POST_TRADE_AGENT = "POST_TRADE_AGENT"
    #: Surveillance 24/7, sans LLM (invariant 3).
    WATCHER = "WATCHER"
    #: Unique composant a disposer d'un acces broker en ecriture.
    EXECUTION_GATEWAY = "EXECUTION_GATEWAY"


class AccessLevel(StrEnum):
    """Effet d'un outil sur le monde exterieur."""

    #: Lecture ou calcul pur : aucun effet de bord observable.
    READ = "READ"
    #: Modifie l'etat du broker. Reserve a l'Execution Gateway.
    WRITE = "WRITE"


#: Roles analystes : ils recommandent, ils n'agissent jamais (invariant 1).
ANALYST_ROLES: frozenset[Role] = frozenset(
    {
        Role.FUNDAMENTAL_AGENT,
        Role.TECHNICAL_AGENT,
        Role.PORTFOLIO_AGENT,
        Role.REVIEW_AGENT,
        Role.POST_TRADE_AGENT,
    }
)

#: Roles auxquels une ecriture broker ne peut jamais etre accordee.
#: Hermes en fait partie : il decide, l'Execution Gateway execute
#: (MASTER section 9, PLAN section 74).
WRITE_FORBIDDEN_ROLES: frozenset[Role] = ANALYST_ROLES | {Role.HERMES, Role.WATCHER}

#: Seul role autorise a detenir un outil d'ecriture.
WRITE_ALLOWED_ROLES: frozenset[Role] = frozenset({Role.EXECUTION_GATEWAY})
