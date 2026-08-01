# Skill — session-trading-gates

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Vérifier, **avant** de proposer une entrée, les contrôles de session que le
Risk Engine réévaluera de son côté (RISK-041) : fenêtres, blackout, entry
lock, marge avant le flat, liquidité, veto, régulateur.

## Entrées

Paire, direction, instant envisagé, watchlist du jour, plan conditionnel.

## Procédure

1. `risk.evaluate_session_gate` : les onze contrôles sont évalués ensemble et
   **tous** les motifs de refus sont rendus, pas seulement le premier
   (RISK-041). Ce sont des faits, pas des avis.
2. Lire les refus les plus fréquents : hors fenêtre de la paire (ROUTINE-009,
   ROUTINE-010), première heure de Londres (ROUTINE-008), entry lock franchi
   (ROUTINE-011, vendredi ROUTINE-013), blackout en cours (ROUTINE-016),
   marge insuffisante avant le flat (RISK-046).
3. Vérifier l'appartenance à la watchlist et la citation du Morning Brief
   (ROUTINE-005, ROUTINE-007, RISK-042).
4. Vérifier le tier de liquidité — tier 3 exclu, tier inconnu traité comme non
   tradable (ROUTINE-023, RISK-043) — et la cohérence d'une croix avec ses
   deux jambes (ROUTINE-024, RISK-044).
5. Lire l'état du régulateur statistique (`get_statistical_regulator`) et le
   veto de biais de fond : ils plafonnent le risque ou refusent (ROUTINE-025,
   ROUTINE-028, ROUTINE-029).
6. Un gate fermé n'est **jamais** compensé par la qualité du setup (TECH-042)
   ni contourné : il n'existe aucun override (RISK-023).

## Outils

`risk.evaluate_session_gate`, `risk.get_trading_day_state`,
`risk.get_statistical_regulator`, `market-data.get_spread` (lecture seule).

## Sortie

`TradingGateEvaluation` (verdict et motifs), reprise dans les `risks` de la
décision et dans le journal en cas de refus (ROUTINE-031).

## Conditions d'arrêt

Verdict obtenu. Gate fermé → `WAIT` avec la condition de réouverture, ou
`NO_TRADE` journalisé (ROUTINE-031).

## Actions interdites

Recalculer une fenêtre ou une heure de Paris soi-même — le calendrier fait foi
(ROUTINE-002, RISK-045) ; « attendre un peu » un gate temporel en gardant la
proposition vivante (RISK-025) ; marteler l'évaluation après un verrou
journalier (RISK-006, RISK-008, RISK-021).

## Version de stratégie

`strategy_versions.risk` et `strategy_versions.routine` — `sheet.md`,
`ameliorations_daytrading.md` §II.5.
