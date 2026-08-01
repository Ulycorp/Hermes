# Skill — post-trade-analysis

> Les règles citées (`FUND-`, `TECH-`, `RISK-`, `EXEC-`, `SYSTEM-`, `ROUTINE-`)
> vivent dans `docs/architecture/business-rules-matrix.md` : ce skill n'en
> recopie aucune (MASTER §7 : pointer vers la couche de règles versionnées, ne
> pas dupliquer).

## Objet

Reconstruire un trade clôturé et qualifier le **processus**, pas seulement le
résultat (MASTER §4.5). Un bon trade perdant existe ; un mauvais trade gagnant
aussi.

## Entrées

Position clôturée, décision d'origine, analyses d'origine, historique de prix,
contexte de routine figé au moment du trade.

## Procédure

1. Reconstruire la chronologie : thèse → setup → décision → exécution → sortie.
2. Qualifier chaque étape avec le vocabulaire imposé : CORRECT/PARTIAL/WRONG,
   GOOD/EARLY/LATE/BAD, GOOD/TOO_TIGHT/TOO_WIDE...
3. Séparer ce qui a fonctionné, échoué, et ce qui était imprévisible.
4. Émettre des leçons **candidates** : `OBSERVATION`, jamais une règle — un
   trade ne change jamais une stratégie (SYSTEM-017).

### Couche day trading

5. Exploiter les quinze champs de contexte enregistrés avec le trade :
   `trading_day_id`, `session`, `trading_phase`, `day_of_week`,
   `driver_of_day`, `watchlist_rank`, `setup_type`, `entry_window`,
   `time_to_flat`, `blackout_distance`, `vwap_context`, `pdh_pdl_context`,
   `asia_range_context`, `post_news_context`, `time_stop_result`. Ils sont
   figés avec le dossier : ils se lisent, ils ne se recalculent pas
   (SYSTEM-020).
6. Juger la **sortie par le temps** autant que par le prix : un
   `FORCED_BY_FLAT` interroge le choix de la fenêtre d'entrée, pas la thèse
   (ROUTINE-012, ROUTINE-020).
7. Vérifier la conformité de routine a posteriori : la paire était-elle dans
   la watchlist (ROUTINE-005), la fenêtre ouverte (ROUTINE-009), le blackout
   respecté (ROUTINE-016), le Morning Brief cité (ROUTINE-007) ? Un écart est
   un défaut de processus, quel qu'ait été le résultat.
8. Un champ de contexte absent se déclare manquant, jamais reconstitué
   (ROUTINE-036, SYSTEM-007).

## Outils

`portfolio.*`, `market-data.get_historical_data`, `technical-analysis.*`
(relecture au moment des faits, `as_of` d'époque — SYSTEM-019).

## Sortie

`PostTradeReport` (`schemas/post_trade_report.schema.json`), contexte de
routine inclus.

## Conditions d'arrêt

Rapport rendu. Déclencheur : toute clôture (câblé en phase 11).

## Actions interdites

Juger la qualité par le seul PnL ; promouvoir une leçon au-delà
d'`OBSERVATION` (SYSTEM-016) ; réécrire l'histoire avec des données
postérieures (SYSTEM-020) ; conclure d'un seul trade sur une session ou un
setup — c'est le rôle de la revue hebdomadaire (ROUTINE-032, ROUTINE-033).

## Version de stratégie

Les versions enregistrées avec le trade (SYSTEM-024), `strategy_versions.routine`
comprise.
