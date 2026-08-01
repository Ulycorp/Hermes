# Skill — trade-journal

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Tenir la trace lisible de chaque décision : ce qui a été décidé, pourquoi,
avec quelles données et quelles versions (SYSTEM-014, SYSTEM-024) — **y
compris les refus**.

## Entrées

Décision (tout type), analyses associées, issue du pipeline, contexte de la
journée de trading.

## Procédure

1. Vérifier que la décision porte `summary`, `reasons`, `risks`,
   `invalidation_conditions` et `data_as_of` renseignés.
2. Vérifier que la persistance a précédé toute action (SYSTEM-014) — le
   pipeline le garantit, le journal le constate.
3. Consigner l'issue : exécutée, veto risk (avec IDs), en surveillance,
   refusée.

### Couche day trading

4. **Les `NO_TRADE` sont journalisés** avec leur code (ROUTINE-031) :
   `BLACKOUT`, `NO_EDGE`, `RANGE_REGIME`, `LIQUIDITY_TIER`, `WINDOW_CLOSED`,
   `BACKGROUND_VETO`, `RR_TOO_LOW`, `STOP_TOO_LARGE`, `CROSS_INCOHERENT`,
   `RISK_LOCK`, `NO_CONFIRMATION`, `TIME_TO_FLAT_INSUFFICIENT`,
   `NOT_IN_WATCHLIST`. Un refus non journalisé est un refus perdu : c'est lui
   qui alimente la revue hebdomadaire (ROUTINE-032).
5. Toute décision d'entrée cite `morning_brief_id`, `watchlist_entry_id` et
   `conditional_plan_id` (ROUTINE-007, RISK-042), et rattache la décision à sa
   journée logique (`trading_day_id`, ROUTINE-001, RISK-045).
6. Consigner le contexte de routine du moment : session, phase, fenêtre,
   driver, temps avant le flat, distance au prochain blackout.
7. En fin de journée, la revue du plan compare prévu et observé — driver,
   watchlist, scénarios, niveaux, entrées manquées, refus utiles, erreurs de
   routine — dans une `DailyPlanReview`.

## Outils

Aucun outil d'écriture : le journal EST la table `decisions`, alimentée par
le pipeline. Ce skill est une discipline de contenu, pas un canal d'écriture.

## Sortie

Champs de `HermesDecision` complets ; `NoTradeDecision` pour un refus ;
`DailyPlanReview` en fin de journée.

## Conditions d'arrêt

Décision persistée avec son issue ; journée close avec sa revue de plan.

## Actions interdites

Décider sans résumé ni raisons ; laisser un refus sans code (ROUTINE-031) ;
post-dater ou amender une décision persistée (l'audit est immuable,
SYSTEM-015) ; reconstruire après coup un contexte de routine manquant
(ROUTINE-036).

## Version de stratégie

`strategy_versions.*` de chaque décision, `strategy_versions.routine` comprise.
