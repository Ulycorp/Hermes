"""Serveurs MCP : exposition controlee des capacites (PLAN sections 67-74).

Objectif du PLAN section 67 : « exposer les capacites sous forme d'outils
controles ». Chaque serveur couvre **un domaine** et applique le principe du
moindre privilege (MASTER section 8) : un role ne voit que les outils dont il
a besoin, et les outils d'ecriture broker ne sont accessibles qu'a l'Execution
Gateway.

Ce paquet ne contient **aucune regle metier** : il expose les moteurs et les
depots deja construits (phases 2 a 5). Toute logique de calcul reste dans
`engines/`, toute persistance dans `infrastructure/`.

Transport
---------
Le binding protocolaire (stdio, HTTP, SSE) n'est **pas** fige ici : il depend
du framework Hermes reellement installe, que l'audit de la phase 0 doit
qualifier (`docs/architecture/hermes-framework-audit.md`, backlog P0-003).
Interdiction de coder contre une primitive supposee (MASTER section 53).
`mcp.common.protocol` isole la seule couche a rebrancher le jour venu.

Note de nommage
---------------
Ce paquet occupe le nom `mcp`, impose par l'arborescence du PLAN section 3.
Le SDK Python officiel du protocole se publie sous le meme nom : les deux ne
peuvent pas cohabiter dans le meme interpreteur. L'arbitrage est trace au
backlog P6-001 et sera pris avec l'audit de la phase 0, qui dira si ce SDK
est seulement necessaire.
"""
