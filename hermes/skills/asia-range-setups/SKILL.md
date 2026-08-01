# Skill — asia-range-setups

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Qualifier les setups adossés au **range asiatique** :
`ASIA_RANGE_BREAKOUT_RETEST`, `SWEEP_RECLAIM`, `INTRADAY_LEVEL_PULLBACK`,
`ASIA_CONTINUATION`.

## Entrées

Paire de la watchlist, range asiatique finalisé, carte intraday, session et
fenêtre d'entrée courantes, driver du jour.

## Procédure

1. `technical-analysis.get_asia_range` : le range se calcule de 01h00 à 08h00
   et n'est exploitable qu'une fois **finalisé** à 08h00 (ROUTINE-034).
2. Aucune entrée entre 08h00 et 09h00 : le premier mouvement de l'open est un
   piège (ROUTINE-008). Le breakout de 08h05 s'observe, il ne se trade pas.
3. `evaluate_intraday_setup` : le moteur qualifie le setup, ses niveaux et sa
   qualité. Une cassure du range se juge **en clôture** (TECH-011) ; un
   `SWEEP_RECLAIM` exige la reprise du niveau balayé, pas la mèche seule.
4. Exiger la confirmation d'exécution : figure sur niveau pertinent plus
   bougie de confirmation clôturée (TECH-023, TECH-024, TECH-026).
5. Vérifier la cohérence avec le driver du jour et la structure H4 : un setup
   contre le driver est au mieux un `WAIT` (TECH-031, TECH-032).
6. Vérifier la fenêtre de la paire (skill `session-trading-gates`,
   ROUTINE-009, ROUTINE-010) et, en session asiatique, le plafond de risque à
   0,5 % avec setups de qualité maximale uniquement (ROUTINE-015, RISK-033).

## Outils

`technical-analysis.get_asia_range`, `technical-analysis.evaluate_intraday_setup`,
`technical-analysis.get_intraday_map`, `technical-analysis.get_confirmation_state`
(lecture seule).

## Sortie

`IntradaySetupCandidate` (type, niveaux, qualité, invalidation), contribution
au verdict `TRADE_CANDIDATE` / `WAIT` / `INVALID` d'une `TechnicalAnalysis`.

## Conditions d'arrêt

Setup qualifié, en attente de confirmation, ou invalidé — trois issues
explicites. Range absent ou non finalisé → pas de setup de range, et le dire
(ROUTINE-036).

## Actions interdites

Trader la cassure d'un range non finalisé ou la première heure de Londres
(ROUTINE-008, ROUTINE-034) ; entrer sur une mèche sans reprise ni confirmation
(TECH-024) ; relever le risque en session asiatique (ROUTINE-015).

## Version de stratégie

`strategy_versions.technical` et `strategy_versions.routine` —
`ameliorations_daytrading.md` §II.2.
