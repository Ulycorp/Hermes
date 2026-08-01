# ADR 005 — Stockage des séries temporelles : table PostgreSQL simple

- **Statut** : accepté — appliqué depuis la phase 2
- **Date** : 2026-07-31 (rédigé rétroactivement, phase 0)
- **Source** : PLAN §2 (« extensions uniquement lorsqu'elles apportent une valeur claire »), §23

## Contexte

Le système stocke des bougies OHLC sur quatre timeframes (W1, D1, H4, H1) pour
un petit nombre de paires. Un snapshot technique charge quelques centaines de
bougies par timeframe.

Ordre de grandeur réel : une paire en H1 sur cinq ans représente environ
30 000 lignes. Dix paires, quatre timeframes : moins d'un million de lignes.
Ce n'est pas un volume qui justifie une base spécialisée.

Deux exigences comptent davantage que la performance :

- **exactitude décimale** — une erreur d'arrondi au cinquième chiffre change
  la distance au stop, donc la taille de position (MASTER §52) ;
- **point-in-time** — aucune lecture ne doit voir une bougie non clôturée.

## Décision

**Une table PostgreSQL ordinaire, `market_candles`.** Pas de TimescaleDB, pas
de pgvector, pas de base dédiée.

Quatre choix structurants :

1. **seules des bougies clôturées sont persistées.** La distinction vit dans
   le contrat `Candle` (`is_closed`) pour les providers ; la base ne stocke
   pas de colonne `is_closed`, parce qu'elle n'a pas de sens sur une ligne
   persistée ;
2. `UNIQUE(pair, timeframe, open_time, source)` : l'ingestion est idempotente
   et rejouable, garantie par la base ;
3. les prix sont en `NUMERIC`, lus en `Decimal` — jamais de flottant, y
   compris dans les indicateurs (pur Python `Decimal`, pas pandas) ;
4. la barrière anti look-ahead est appliquée à la **lecture**
   (`close_time <= as_of`), et centralisée dans
   `engines/technical/series.py::prepare_series`.

## Alternatives écartées

| Alternative | Raison du rejet |
|---|---|
| TimescaleDB | hypertables et compression résolvent un problème de volume que le système n'a pas ; ajoute une extension à installer et à sauvegarder sur le VPS |
| Fichiers Parquet | pas de contrainte d'unicité, donc plus d'idempotence d'ingestion garantie ; complique la jointure avec l'état de trading |
| pandas / numpy pour les indicateurs | flottants IEEE-754 et dépendance à libm : la reproductibilité passe avant la performance (MASTER §55) |
| Colonne `is_closed` en base | une bougie non clôturée n'est jamais persistée ; la colonne serait toujours `true` |

## Conséquences

- Le retour sur cette décision est peu coûteux : passer à TimescaleDB
  reviendrait à convertir `market_candles` en hypertable sans changer une
  ligne de code applicatif.
- Les indicateurs en `Decimal` pur sont plus lents que numpy — c'est un choix
  assumé, mesuré comme sans impact aux volumes visés.
- Le déclencheur d'un réexamen serait l'ajout de données tick, ou un backtest
  multi-années sur beaucoup de paires (phases 12-13).
