# ADR 002 — Event Bus : outbox PostgreSQL plutôt qu'un courtier

- **Statut** : accepté — table `events` livrée en phase 1, worker en phase 9
- **Date** : 2026-07-31 (phase 0)
- **Source** : MASTER §14, PLAN §2

## Contexte

L'invariant 6 impose une autonomie événementielle : un watcher léger émet des
événements, une politique de routage décide `IGNORE` / `UPDATE_STATE` /
`DETERMINISTIC_CHECK` / `WAKE_HERMES` / `KILL_SWITCH`. Hermes ne scrute jamais
le marché.

Le volume réel est faible : quelques paires, quatre timeframes, deux trades
par jour au maximum. L'exigence forte n'est pas le débit mais **l'absence de
doublon** — un événement traité deux fois pourrait réveiller Hermes deux fois
sur la même condition et produire deux décisions.

Le PLAN §2 tranche déjà partiellement : *« MVP : PostgreSQL outbox + worker,
ou Redis Streams si la gestion événementielle devient trop complexe. Éviter
Kafka pour le MVP. »*

## Décision

**Outbox PostgreSQL + worker.** Les événements sont écrits dans la table
`events` dans la **même transaction** que le changement d'état qui les
produit ; un worker les consomme ensuite.

`events.deduplication_key` est `UNIQUE` : la déduplication est une garantie de
la base, pas une discipline de code.

## Alternatives écartées

| Alternative | Raison du rejet |
|---|---|
| Kafka | explicitement écarté par le PLAN pour le MVP ; exploitation disproportionnée face à quelques dizaines d'événements par jour |
| Redis Streams | ajoute un second système à sauvegarder et à surveiller ; l'écriture d'un événement ne serait plus dans la transaction métier, ce qui rouvre la fenêtre « état modifié mais événement perdu » |
| Appels directs entre composants | supprime la traçabilité et la relecture ; MASTER §14 impose un bus |

## Conséquences

- L'écriture d'un événement et le changement d'état sont **atomiques** : le
  problème classique « j'ai changé l'état mais l'événement s'est perdu » ne
  peut pas se produire.
- La livraison est *at-least-once* : tout consommateur doit être idempotent.
  C'est déjà le cas des transitions du Risk Engine, idempotentes par
  identifiant.
- Le passage à Redis Streams reste possible sans toucher aux producteurs si
  le worker reste la seule frontière de consommation.
