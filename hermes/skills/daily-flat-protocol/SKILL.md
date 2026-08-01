# Skill — daily-flat-protocol

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Conduire la fin de journée : time stop, entry lock, **flat obligatoire**. À
l'instant du reset, `open_positions` vaut 0 — sinon `FLAT_VIOLATION` et kill
switch (ROUTINE-022, RISK-040).

## Entrées

Positions ouvertes et ordres en attente, échéances du calendrier (entry lock,
pré-flat, flat), jour de la semaine.

## Procédure

1. Lire les échéances du jour dans `get_trading_day_state` : entry lock, flat,
   et leurs variantes du vendredi (ROUTINE-011, ROUTINE-012, ROUTINE-013).
2. Après l'entry lock, plus aucune nouvelle entrée — la gestion des positions
   existantes reste possible (ROUTINE-011).
3. Time stop : à l'échéance calculée (ouverture + durée, fin de session du
   setup, flat), répondre `KEEP`, `CLOSE` ou `FORCED_BY_FLAT` (ROUTINE-020).
   La question est « le trade a-t-il encore une raison d'exister ? », pas « où
   en est le PnL ? ».
4. Au pré-flat, décider explicitement de chaque position ; au flat, tout est
   fermé, positions **et** ordres en attente, sans exception ni prolongation
   (ROUTINE-012, ROUTINE-021).
5. Une clôture passe par le Risk Engine puis l'Execution Gateway comme toute
   opération de marché (SYSTEM-008, EXEC-001) ; elle est idempotente
   (EXEC-016) et ne porte que sur une position réellement ouverte (RISK-031).
6. Issue par position : `NOTHING_TO_CLOSE`, `CLOSED`, `PARTIAL`, `FAILED`. Un
   `PARTIAL` ou un `FAILED` est une alerte immédiate, pas une ligne de
   journal — la réconciliation prend le relais (EXEC-012, EXEC-013).

## Outils

`risk.get_trading_day_state`, `portfolio.get_positions`,
`broker-read.get_positions`, `risk.evaluate_trade` (pour la clôture)
— aucune écriture broker ici (EXEC-009).

## Sortie

`FlatOperation` par position et `TimeStopPolicy` appliquée ; état journalier
clos avec `open_positions = 0`.

## Conditions d'arrêt

Flat constaté sur la vérité broker, pas sur l'état local. Écart local/broker →
alerte et réconciliation (EXEC-013).

## Actions interdites

Prolonger une position au-delà du flat pour « laisser respirer le trade »
(ROUTINE-021) ; garder un ordre en attente pour le lendemain (ROUTINE-012) ;
ouvrir après l'entry lock (ROUTINE-011) ; déclarer le flat sans l'avoir
vérifié côté broker.

## Version de stratégie

`strategy_versions.routine` — `routine_quotidienne_daytrading.md` §21h30-22h45.
