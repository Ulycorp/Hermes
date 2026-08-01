# Skill — weekly-trading-review

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Conduire la revue hebdomadaire du vendredi : mise à jour du **biais de fond**
et lecture des statistiques segmentées (ROUTINE-032).

## Entrées

Trades clôturés de la semaine avec leurs champs de contexte (session, setup,
driver, fenêtre, qualité), état du régulateur statistique, biais de fond
courant, `NO_TRADE` journalisés (ROUTINE-031).

## Procédure

1. Segmenter : par session, par paire, par type de setup, par driver, par
   fenêtre d'entrée. Une statistique sans segment n'apprend rien.
2. Lire l'espérance par segment. Sous l'échantillon minimal, **aucune
   conclusion** : le régulateur reste `NORMAL` (RISK-038) et `summarize` rend
   l'absence de résultat, pas un zéro.
3. Lire le régulateur : espérance significativement négative sur 30 trades →
   risque divisé par deux (ROUTINE-028, RISK-036) ; toujours négative sur 40 →
   arrêt et revue (ROUTINE-029, RISK-037). Ce sont des faits calculés, pas des
   décisions à prendre.
4. Mettre à jour le biais de fond — **hebdomadairement, jamais en cours de
   semaine** (ROUTINE-026).
5. Proposer une décision par segment : `KEEP_ACTIVE`, `REDUCE_RISK`,
   `DISABLE_SESSION`, `DISABLE_PAIR`, `DISABLE_SETUP`, `REQUIRE_REVIEW` — une
   coupure exige un échantillon suffisant (ROUTINE-033).
6. Toute conclusion reste une **observation** : elle suit le cycle des leçons
   et ne devient jamais une règle par elle-même (SYSTEM-016, SYSTEM-017,
   SYSTEM-018).

## Outils

`experience.*` (recherche et statistiques), `risk.get_statistical_regulator`,
`portfolio.*` (lecture seule).

## Sortie

`WeeklyReview` avec ses `SegmentStatistics`, le `BackgroundBias` mis à jour et
les `WeeklyDecision` proposées.

## Conditions d'arrêt

Revue rendue. Échantillon insuffisant → le dire et ne rien couper
(ROUTINE-033, RISK-038).

## Actions interdites

Conclure sur quelques trades ; changer le biais de fond hors revue
(ROUTINE-026) ; promouvoir une leçon au-delà d'`OBSERVATION` (SYSTEM-016) ;
modifier une limite de risque — les plafonds ne sont pas négociables
(RISK-023).

## Version de stratégie

`strategy_versions.routine` — `ameliorations_daytrading.md` §III.2.
