# ADR 001 — PostgreSQL comme source de vérité opérationnelle

- **Statut** : accepté — appliqué depuis la phase 1
- **Date** : 2026-07-31 (rédigé rétroactivement, phase 0)
- **Source** : MASTER §16, PLAN §2

## Contexte

Le système doit répondre plusieurs mois plus tard à : *« quelles règles
s'appliquaient à ce trade, quel était l'état du risque, pourquoi cet ordre
a-t-il été refusé ? »*. Il tourne des semaines sans surveillance sur un VPS,
et doit survivre à un redémarrage sans perdre ni dupliquer une position.

Deux propriétés priment sur toutes les autres (MASTER §55 :
`sécurité > intégrité des données > …`) :

1. une décision doit être persistée **avant** d'agir ;
2. un rejeu ne doit jamais produire un second ordre.

## Décision

**PostgreSQL est la source de vérité opérationnelle**, accédée en asynchrone
via SQLAlchemy 2.x + asyncpg, migrée par Alembic.

Trois conséquences engagées volontairement :

- **l'idempotence est portée par des contraintes d'unicité en base**, jamais
  par du code applicatif : `events.deduplication_key`,
  `orders.execution_request_id`, `orders.client_order_id`,
  `orders.approval_id`, `positions.broker_position_id`. Seule la base peut
  trancher une course entre deux requêtes concurrentes ;
- les montants et prix sont stockés en `NUMERIC`, jamais en flottant ;
- les colonnes énumérées sont des `VARCHAR` + `CHECK` générés depuis les
  énumérations du domaine, et non des types `ENUM` natifs.

## Alternatives écartées

| Alternative | Raison du rejet |
|---|---|
| SQLite | pas de concurrence multi-processus sérieuse ; or watcher, scheduler et gateway écrivent en parallèle |
| MongoDB | l'intégrité transactionnelle et les contraintes d'unicité sont ici le cœur du sujet, pas la souplesse de schéma |
| Event store pur | reconstruire l'état courant à chaque lecture complique le Risk Engine sans bénéfice ; l'audit est déjà couvert par `audit_log` et les évaluations persistées |
| `ENUM` natifs PostgreSQL | coûteux à faire évoluer en migration, pour un gain nul face à `VARCHAR` + `CHECK` |

## Conséquences

- Toute règle d'unicité métier doit exister **en migration**, pas seulement
  dans un test.
- Le développement local sans Docker est limité : les migrations se
  vérifient hors-ligne (`alembic upgrade head --sql`) et l'intégration
  s'exécute en CI sur un PostgreSQL jetable (backlog P1-006).
- Le passage éventuel à TimescaleDB est traité séparément — voir ADR 005.
